package dev.tangent.api.feed;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.knowledge.Evidence;
import dev.tangent.api.knowledge.KnowledgeRepository;
import dev.tangent.api.onboarding.OnboardingRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.JwtRequestPostProcessor;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;
import tools.jackson.databind.ObjectMapper;

/** Same properties as BridgeIT, to share its context. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class FeedIT {

	@Autowired
	WebApplicationContext context;

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	StringRedisTemplate redis;

	@Autowired
	ObjectMapper json;

	@Autowired
	TrailPool pool;

	@Autowired
	KnowledgeRepository knowledge;

	@Autowired
	OnboardingRepository onboarding;

	private MockMvc mvc;

	@BeforeEach
	void setUp() {
		mvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
		redis.delete(List.of(TrailPool.POOL, TrailPool.POPULAR, TrailPool.DAY));
	}

	private Feed feed(JwtRequestPostProcessor who) throws Exception {
		var request = get("/api/feed");
		var body = mvc.perform(who == null ? request : request.with(who)).andReturn().getResponse().getContentAsString();
		return json.readValue(body, Feed.class);
	}

	/** Similarity to a concept made with 1 is {@code x}. */
	private long concept(String title, double x) {
		var v = new StringBuilder("[").repeat("0,", 30).append(x + "," + Math.sqrt(1 - x * x));
		v.repeat(",0", 352).append(']'); // no other test uses these two dimensions
		return jdbc.queryForObject("""
				INSERT INTO concepts (title, summary, embedding) VALUES (?, 'x', ?::halfvec)
				ON CONFLICT (title) DO UPDATE SET embedding = excluded.embedding RETURNING id""", Long.class, title, v.toString());
	}

	/** Five more steps, so a trail can start here. */
	private List<Long> trailFrom(long seed, String name) {
		var path = new ArrayList<>(List.of(seed));
		for (int i = 1; i < TrailPool.LENGTH; i++) {
			path.add(concept(name + " " + i, 0.1));
			edge(path.get(i - 1), path.get(i), 1);
		}
		return path;
	}

	private void edge(long src, long dst, double weight) {
		jdbc.update("""
				INSERT INTO concept_edges (src_id, dst_id, source, weight) VALUES (?, ?, 'clickstream', ?)
				ON CONFLICT DO NOTHING""", src, dst, weight);
	}

	private long experiment(String name, String kind, Long ranker) {
		jdbc.update("UPDATE experiments SET stopped_at = now() WHERE stopped_at IS NULL");
		return jdbc.queryForObject("""
				INSERT INTO experiments (name, kind, ranker_id, readers, days) VALUES (?, ?, ?, 20, 7) RETURNING id""", Long.class,
				name, kind, ranker);
	}

	private Feed feedDuring(JwtRequestPostProcessor who, String name, Long ranker) throws Exception {
		experiment(name, "interleave", ranker);
		return feed(who);
	}

	private List<String> picks(Feed feed) {
		return jdbc.queryForList("""
				SELECT item->>'pick' FROM feed_lists, jsonb_array_elements(items) AS item WHERE id = ?""", String.class, feed.id());
	}

	@Test
	void popularTrailsAreMadeInAdvanceAndPersonalOnesFollowWhatTheyKnow() throws Exception {
		assertThat(feed(null)).isEqualTo(new Feed(null, false, List.of())); // before the first night

		var octopus = trailFrom(concept("Octopus", 0.2), "Feed Octopus"); // both are onboarding topics
		var jazz = trailFrom(concept("Jazz", 0.2), "Feed Jazz");
		concept("Chess", 0.2); // leads nowhere
		assertThat(pool.isCurrent()).isFalse();
		int made = pool.rebuild();
		assertThat(pool.isCurrent()).isTrue();

		var popular = feed(null);
		assertThat(popular.personal()).isFalse();
		assertThat(popular.trails()).extracting(FeedCard::title).contains("Octopus", "Jazz").doesNotContain("Chess");
		var card = popular.trails().stream().filter(c -> c.title().equals("Jazz")).findFirst().orElseThrow();
		assertThat(card.stops()).containsExactly("Feed Jazz 1", "Feed Jazz 2", "Feed Jazz 3", "Feed Jazz 4", "Feed Jazz 5");
		assertThat(jdbc.queryForList("SELECT concept_id FROM trail_steps WHERE trail_id = ? ORDER BY position", Long.class,
				card.trailId())).isEqualTo(jazz);

		// Another night adds no copies.
		long saved = jdbc.queryForObject("SELECT count(*) FROM trails", Long.class);
		assertThat(pool.rebuild()).isEqualTo(made);
		assertThat(jdbc.queryForObject("SELECT count(*) FROM trails", Long.class)).isEqualTo(saved);

		// What the app reports about the list is accepted and stored, ready for training.
		mvc.perform(post("/api/events").contentType(MediaType.APPLICATION_JSON).content("""
				{"events":[{"eventId":"%s","type":"feed_view","occurredAt":"%s","props":{"feedId":"%s","seen":2}},
				           {"eventId":"%s","type":"feed_open","trailId":"%s","occurredAt":"%s","props":{"feedId":"%s","position":0}}]}
				""".formatted(UUID.randomUUID(), Instant.now(), popular.id(), UUID.randomUUID(), card.trailId(), Instant.now(),
				popular.id()))).andExpect(status().is2xxSuccessful());
		await().atMost(Duration.ofSeconds(30))
			.untilAsserted(() -> assertThat(jdbc.queryForObject("""
					SELECT count(*) FROM interaction_events e JOIN feed_lists f ON f.id::text = e.props->>'feedId'
					WHERE f.id = ? AND e.type IN ('feed_view', 'feed_open')""", Long.class, popular.id())).isEqualTo(2));

		// Someone new gets today's selection, but not as theirs.
		var reader = jwt().jwt(t -> t.subject("feed-1"));
		assertThat(feed(reader).personal()).isFalse();
		assertThat(feed(reader).trails()).extracting(FeedCard::title).contains("Octopus", "Jazz");
		UUID user = jdbc.queryForObject("SELECT id FROM users WHERE auth_subject = 'feed-1'", UUID.class);

		// What they know leads on to its neighbour, without waiting for the night.
		long known = concept("Feed Known", 1);
		long next = concept("Feed Next", 0.7);
		edge(known, next, 1);
		trailFrom(next, "Feed Next");
		trailFrom(concept("Feed Lookalike", 0.72), "Feed Lookalike"); // nothing links to these two
		trailFrom(concept("Feed Second Lookalike", 0.72), "Feed Second Lookalike");
		knowledge.record(user, List.of(known), Evidence.SAYS_KNOWN, Instant.now());
		var personal = feed(reader);
		assertThat(personal.personal()).isTrue();
		assertThat(personal.trails().getFirst().title()).isEqualTo("Feed Next");
		assertThat(personal.trails().getFirst().reason()).isEqualTo("Because you know Feed Known");
		assertThat(personal.trails()).filteredOn(c -> c.reason().equals("Similar to Feed Known")).singleElement()
			.satisfies(c -> assertThat(c.title()).endsWith("Lookalike"));

		// What was offered is kept with what the ranker would have known; a ranker that can't be asked changes nothing.
		var row = jdbc.queryForMap("""
				SELECT user_id, ranker_id, items->0->>'trailId' AS first, items->0->'features'->>'frontier' AS frontier,
				       (items->0->'features'->>'closest_known')::float8 AS closest, jsonb_array_length(items) AS size
				FROM feed_lists WHERE id = ?""", personal.id());
		assertThat(row).containsEntry("user_id", user)
			.containsEntry("ranker_id", null)
			.containsEntry("first", personal.trails().getFirst().trailId().toString())
			.containsEntry("frontier", "1.0")
			.containsEntry("size", personal.trails().size());
		assertThat((double) row.get("closest")).isCloseTo(0.7, org.assertj.core.data.Offset.offset(0.01));
		jdbc.update("INSERT INTO ranker_models (model, features, metrics, active) VALUES ('x', '{clicks}', '{}', true)");
		assertThat(feed(reader).trails()).isEqualTo(personal.trails());
		jdbc.update("DELETE FROM ranker_models");

		// In a test they keep one group, recorded even though its ranker can't be asked.
		long ranker = jdbc.queryForObject("""
				INSERT INTO ranker_models (model, features, metrics) VALUES ('x', '{clicks}', '{}') RETURNING id""", Long.class);
		long split = experiment("feed-split", "split", ranker);
		String arm = new Experiment(split, "feed-split", false, ranker).arm(user);
		var tested = feed(reader);
		assertThat(tested.trails()).isEqualTo(personal.trails());
		assertThat(jdbc.queryForMap("SELECT experiment_id, arm, ranker_id FROM feed_lists WHERE id = ?", tested.id()))
			.containsEntry("experiment_id", split)
			.containsEntry("arm", arm)
			.containsEntry("ranker_id", null);

		// Interleaved, both orders pick; without the ranker nobody gets credit.
		assertThat(picks(feedDuring(reader, "feed-mixed", null))).hasSizeGreaterThan(1).contains("a", "b");
		assertThat(picks(feedDuring(reader, "feed-mixed-down", ranker))).isNotEmpty().containsOnlyNulls();
		jdbc.update("UPDATE experiments SET stopped_at = now() WHERE stopped_at IS NULL");
		assertThat(jdbc.queryForMap("SELECT experiment_id, arm FROM feed_lists WHERE id = ?", feed(reader).id()))
			.containsEntry("experiment_id", null)
			.containsEntry("arm", null);

		// A trail whose topic they have read is not offered again.
		knowledge.record(user, List.of(octopus.getFirst()), Evidence.VIEWED, Instant.now());
		assertThat(feed(reader).trails()).extracting(FeedCard::title).doesNotContain("Octopus").contains("Jazz");

		// Nothing changed: the stored copy is served.
		String key = "feed:user:" + user;
		String stored = redis.opsForValue().get(key);
		redis.opsForValue().set(key, stored.replace("Feed Next", "From Redis"));
		assertThat(feed(reader).trails().getFirst().title()).isEqualTo("From Redis");

		// Interests come before the rest of the selection.
		var other = jwt().jwt(t -> t.subject("feed-2"));
		feed(other);
		UUID fan = jdbc.queryForObject("SELECT id FROM users WHERE auth_subject = 'feed-2'", UUID.class);
		String slug = pool.entries().stream().filter(e -> e.card().title().equals("Jazz")).findFirst().orElseThrow().interest();
		onboarding.save(fan, List.of(slug), List.of(), List.of());
		var chosen = feed(other);
		assertThat(chosen.personal()).isTrue();
		assertThat(pool.entries().stream().filter(e -> e.card().equals(chosen.trails().getFirst())).findFirst().orElseThrow()
			.interest()).isEqualTo(slug);
	}
}
