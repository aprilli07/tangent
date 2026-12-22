package dev.tangent.api.event;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.knowledge.Evidence;
import dev.tangent.api.knowledge.KnowledgeRepository;
import org.apache.kafka.clients.consumer.Consumer;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import tools.jackson.databind.ObjectMapper;

/** Same properties as BridgeIT, to share its context. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class EventPipelineIT {

	private static final String TOPIC = "user.events";

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	KafkaTemplate<String, String> kafka;

	@Autowired
	ConsumerFactory<String, String> consumers;

	@Autowired
	ObjectMapper json;

	@Autowired
	KnowledgeRepository knowledge;

	@Autowired
	dev.tangent.api.trail.TrailRepository trails;

	@Autowired
	TrendingCounter trending;

	@Autowired
	TrendingController trendingController;

	private long concept(String title) {
		return jdbc.queryForObject("INSERT INTO concepts (title, summary) VALUES (?, 'x') RETURNING id", Long.class, title);
	}

	private UUID user(String subject) {
		return jdbc.queryForObject("INSERT INTO users (auth_subject) VALUES (?) RETURNING id", UUID.class, subject);
	}

	private static InteractionEvent event(String type, UUID user, Long concept, Instant at) {
		return new InteractionEvent(UUID.randomUUID(), user, null, concept, type, null, at, Map.of("position", 2));
	}

	private double pKnown(UUID user, long concept) {
		return jdbc.queryForObject("SELECT p_known FROM user_concept_knowledge WHERE user_id = ? AND concept_id = ?",
				Double.class, user, concept);
	}

	private double score(long concept) {
		return trending.top(24, 10_000).stream().filter(t -> t.conceptId() == concept).mapToDouble(TrendingCounter.Trend::score)
			.sum();
	}

	@Test
	void replayingTheStreamChangesNothing() throws Exception {
		UUID user = user("pipeline-1");
		long known = concept("Pipeline Known");
		long read = concept("Pipeline Read");
		Instant now = Instant.now();
		var events = List.of(event("know_it", user, known, now), event("go_deeper", user, read, now),
				event("card_view", user, read, now));
		var last = event("trail_complete", user, null, now);

		for (int pass = 1; pass <= 2; pass++) {
			for (var e : events) {
				kafka.send(TOPIC, user.toString(), json.writeValueAsString(e)).get();
			}
		}
		kafka.send(TOPIC, user.toString(), json.writeValueAsString(last)).get(); // same key: read after the rest

		await().atMost(Duration.ofSeconds(30)).untilAsserted(() -> {
			assertThat(jdbc.queryForObject("SELECT count(*) FROM interaction_events WHERE event_id = ?", Long.class,
					last.eventId())).isOne();
			assertThat(pKnown(user, known)).isCloseTo(0.9, org.assertj.core.data.Offset.offset(1e-6));
			assertThat(score(read)).isEqualTo(4); // go_deeper 3 + card_view 1, once each
			assertThat(pKnown(user, read)).isBetween(0.5, 0.7); // viewed and read, counted once each
		});
		assertThat(jdbc.queryForObject("SELECT count(*) FROM interaction_events WHERE user_id = ?", Long.class, user))
			.isEqualTo(4);
		var row = jdbc.queryForMap("SELECT type, concept_id, props->>'position' AS position FROM interaction_events WHERE event_id = ?",
				events.getFirst().eventId());
		assertThat(row).containsEntry("type", "know_it").containsEntry("concept_id", known).containsEntry("position", "2");
	}

	@Test
	void unusableMessagesAreParkedAndDoNotBlockTheRest() throws Exception {
		UUID user = UUID.randomUUID();
		var good = event("card_view", user, null, Instant.now());
		kafka.send(TOPIC, user.toString(), "{not json").get();
		kafka.send(TOPIC, user.toString(), "{\"type\":\"card_view\",\"userId\":\"" + user + "\"}").get();
		kafka.send(TOPIC, user.toString(), json.writeValueAsString(good)).get();

		await().atMost(Duration.ofSeconds(30))
			.untilAsserted(() -> assertThat(jdbc.queryForObject("SELECT count(*) FROM interaction_events WHERE user_id = ?",
					Long.class, user)).isOne());
		try (Consumer<String, String> dlt = consumers.createConsumer("test-events-dlt", "test")) {
			dlt.subscribe(List.of(TOPIC + "-dlt"));
			await().atMost(Duration.ofSeconds(30)).until(() -> {
				for (var r : dlt.poll(Duration.ofMillis(500))) {
					if ("{not json".equals(r.value())) {
						return true;
					}
				}
				return false;
			});
		}
	}

	@Test
	void evidenceGivesTheSameKnowledgeInAnyOrder() {
		UUID one = user("pipeline-2");
		UUID other = user("pipeline-3");
		long c = concept("Pipeline Changed My Mind");
		Instant monday = Instant.now().minus(3, ChronoUnit.DAYS);
		Instant tuesday = monday.plus(1, ChronoUnit.DAYS);
		Instant wednesday = monday.plus(2, ChronoUnit.DAYS);

		knowledge.record(one, List.of(c), Evidence.SAYS_KNOWN, monday);
		knowledge.record(one, List.of(c), Evidence.SAYS_NEW, tuesday);
		knowledge.record(one, List.of(c), Evidence.READ, wednesday);

		knowledge.record(other, List.of(c), Evidence.READ, wednesday);
		knowledge.record(other, List.of(c), Evidence.SAYS_NEW, tuesday);
		knowledge.record(other, List.of(c), Evidence.SAYS_KNOWN, monday);
		knowledge.record(other, List.of(c), Evidence.READ, monday); // an older one doesn't replace the last

		assertThat(pKnown(one, c)).isEqualTo(pKnown(other, c)).isBetween(0.4, 0.5);

		// Signed-out devices and concepts that don't exist are skipped; a skipped card leaves nothing.
		knowledge.record(UUID.randomUUID(), List.of(c), Evidence.READ, monday);
		knowledge.record(one, List.of(-1L), Evidence.READ, monday);
		long skipped = concept("Pipeline Skipped");
		knowledge.record(one, List.of(skipped), Evidence.VIEWED, monday);
		knowledge.record(one, List.of(skipped), Evidence.SKIPPED, tuesday);
		assertThat(knowledge.direct(one)).containsOnlyKeys(c);
	}

	@Test
	void finishingATrailCountsForEveryCardSeenInIt() throws Exception {
		UUID user = user("pipeline-4");
		long seen = concept("Pipeline Finished");
		long passed = concept("Pipeline Passed Over");
		UUID trail = trails.save("Pipeline Finished", 0, List.of(seen, passed));
		Instant now = Instant.now();
		for (var e : List.of(event("card_view", user, seen, now), event("card_view", user, passed, now),
				event("skip", user, passed, now), new InteractionEvent(UUID.randomUUID(), user, trail, null,
						"trail_complete", null, now, Map.of()))) {
			kafka.send(TOPIC, user.toString(), json.writeValueAsString(e)).get();
		}
		await().atMost(Duration.ofSeconds(30))
			.untilAsserted(() -> assertThat(pKnown(user, seen)).isBetween(0.4, 0.5));
		assertThat(knowledge.direct(user)).containsOnlyKeys(seen);
	}

	@Test
	void trendsCountPeopleNotClicksAndForgetOldEvents() {
		long c = concept("Pipeline Trend");
		Instant now = Instant.now();
		UUID keen = UUID.randomUUID();

		assertThat(trending.count(event("save", keen, c, now))).isTrue();
		assertThat(trending.count(event("save", keen, c, now))).isFalse(); // the same person again
		assertThat(trending.count(event("save", UUID.randomUUID(), c, now))).isTrue();
		assertThat(trending.count(event("know_it", UUID.randomUUID(), c, now))).isFalse();
		assertThat(trending.count(event("save", UUID.randomUUID(), c, now.minus(30, ChronoUnit.DAYS)))).isFalse();
		assertThat(trending.count(event("save", UUID.randomUUID(), c, now.minus(3, ChronoUnit.DAYS)))).isTrue();
		assertThat(trending.count(event("save", keen, -5L, now))).isTrue(); // not a concept

		assertThat(score(c)).isEqualTo(6);
		assertThat(trending.top(TrendingCounter.MAX_HOURS, 10_000)).contains(new TrendingCounter.Trend(c, 9));
		assertThat(trendingController.trending(24, 50)).extracting(t -> t.concept().id()).contains(c).doesNotContain(-5L);
	}
}
