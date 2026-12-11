package dev.tangent.api.ingest;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

import java.time.Duration;
import java.util.List;
import java.util.Map;

import dev.tangent.api.TestcontainersConfiguration;
import org.apache.kafka.clients.consumer.Consumer;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;

/** Runs against real Postgres (pgvector) and Kafka containers. Requires Docker. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest
class SummaryLoaderIT {

	private static final String TOPIC = "raw.content.wikipedia";

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	SummaryWriter writer;

	@Autowired
	KafkaTemplate<String, String> kafka;

	@Autowired
	ConsumerFactory<String, String> consumers;

	private long insertConcept(String title, String qid) {
		return jdbc.queryForObject("INSERT INTO concepts (title, qid) VALUES (?, ?) RETURNING id", Long.class, title,
				qid);
	}

	private static ContentNodeMessage message(String title, String pageId, String qid) {
		return new ContentNodeMessage("wikipedia", pageId, "article", title, title + " is a test summary.",
				"Test road in Testland", "https://en.wikipedia.org/wiki/" + title.replace(' ', '_'), "https://upload.example/" + pageId + ".jpg",
				"CC BY-SA 4.0", "Wikipedia contributors, \"" + title + "\"", qid == null ? List.of() : List.of(qid));
	}

	private Map<String, Object> conceptRow(long id) {
		return jdbc.queryForMap(
				"SELECT id, qid, title, summary, short_description, thumbnail_url, updated_at FROM concepts WHERE id = ?", id);
	}

	private int count(String sql, Object... args) {
		return jdbc.queryForObject(sql, Integer.class, args);
	}

	@Test
	void replayingTheSameMessageGivesIdenticalRows() {
		long id = insertConcept("Replay Test Road", null);
		var m = message("Replay Test Road", "900001", "Q900001");

		assertThat(writer.apply(m)).isEqualTo(SummaryWriter.Outcome.UPDATED);
		var first = conceptRow(id);
		assertThat(writer.apply(m)).isEqualTo(SummaryWriter.Outcome.UPDATED);

		assertThat(conceptRow(id)).isEqualTo(first);
		assertThat(first.get("qid")).isEqualTo("Q900001");
		assertThat(first.get("summary")).isEqualTo("Replay Test Road is a test summary.");
		assertThat(first.get("short_description")).isEqualTo("Test road in Testland");
		assertThat(count("SELECT count(*) FROM content_items WHERE source = 'wikipedia' AND external_id = '900001'"))
			.isEqualTo(1);
		assertThat(count("SELECT count(*) FROM content_concepts WHERE concept_id = ?", id)).isEqualTo(1);
	}

	@Test
	void updatedAtMovesOnlyWhenTheSummaryChanges() {
		// make embed re-embeds rows whose updated_at is newer than embedded_at; a re-fetch that only
		// adds a description must not trigger that for every concept.
		long id = insertConcept("Stable Summary Road", null);
		writer.apply(message("Stable Summary Road", "900005", null));
		jdbc.update("UPDATE concepts SET updated_at = '2026-01-01', short_description = NULL WHERE id = ?", id);

		writer.apply(message("Stable Summary Road", "900005", null));
		var row = conceptRow(id);
		assertThat(row.get("short_description")).isEqualTo("Test road in Testland");
		assertThat(row.get("updated_at").toString()).startsWith("2026-01-01");

		var changed = new ContentNodeMessage("wikipedia", "900005", "article", "Stable Summary Road", "A new summary.",
				null, "https://en.wikipedia.org/wiki/Stable_Summary_Road", null, null, null, List.of());
		writer.apply(changed);
		assertThat(conceptRow(id).get("updated_at").toString()).doesNotStartWith("2026-01-01");
	}

	@Test
	void titlesOutsideTheGraphAreSkipped() {
		assertThat(writer.apply(message("Not In Graph 123", "900002", "Q900002")))
			.isEqualTo(SummaryWriter.Outcome.UNKNOWN_CONCEPT);
		assertThat(count("SELECT count(*) FROM content_items WHERE external_id = '900002'")).isZero();
	}

	@Test
	void qidAlreadyOwnedByAnotherConceptIsNotStolen() {
		insertConcept("Owner Concept", "Q900003");
		long redirect = insertConcept("Redirect Title", null);

		assertThat(writer.apply(message("Redirect Title", "900003", "Q900003")))
			.isEqualTo(SummaryWriter.Outcome.UPDATED);

		var row = conceptRow(redirect);
		assertThat(row.get("qid")).isNull();
		assertThat(row.get("summary")).isEqualTo("Redirect Title is a test summary.");
	}

	@Test
	void consumesFromKafkaAndParksMalformedMessagesOnTheDlt() throws Exception {
		long id = insertConcept("Kafka Test Road", null);
		String json = """
				{"source":"wikipedia","external_id":"900004","kind":"article","title":"Kafka Test Road",
				 "summary":"From Kafka.","url":"https://en.wikipedia.org/wiki/Kafka_Test_Road",
				 "media_url":null,"license":"CC BY-SA 4.0","attribution":"x","qids":["Q900004"],
				 "fetched_at":"2026-12-10T00:00:00Z"}""";

		kafka.send(TOPIC, "wikipedia:900004", json).get();
		kafka.send(TOPIC, "wikipedia:900004", json).get();   // replay
		kafka.send(TOPIC, "bad", "{not json").get();

		await().atMost(Duration.ofSeconds(30))
			.untilAsserted(() -> assertThat(conceptRow(id).get("summary")).isEqualTo("From Kafka."));
		assertThat(count("SELECT count(*) FROM content_items WHERE external_id = '900004'")).isEqualTo(1);

		try (Consumer<String, String> dlt = consumers.createConsumer("test-dlt", "test")) {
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
}
