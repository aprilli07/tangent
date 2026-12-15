package dev.tangent.api.ingest;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.awaitility.Awaitility.await;

import java.time.Duration;
import java.util.List;
import java.util.Map;

import dev.tangent.api.TestcontainersConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;

/** Same Spring setup as SummaryLoaderIT, so both share one context and set of containers. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest
class ContentLoaderIT {

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	ContentWriter writer;

	@Autowired
	KafkaTemplate<String, String> kafka;

	private static final String PAPER = """
			{"source":"openalex","external_id":"W%s","kind":"paper","title":"Long Short-Term Memory",
			 "summary":%s,"description":"Article (1997) by Sepp Hochreiter and Jürgen Schmidhuber",
			 "url":"https://doi.org/10.1162/neco.1997.9.8.1735","media_url":null,"license":"CC BY",
			 "attribution":"Sepp Hochreiter and Jürgen Schmidhuber, Neural Computation, 1997","qids":[],
			 "meta":{"year":1997,"cited_by_count":138273,"qid_hints":[{"qid":"Q18599","score":0.49}]},
			 "fetched_at":"2026-12-14T00:00:00Z"}""";

	private static ContentNodeMessage message(String json) {
		return new tools.jackson.databind.json.JsonMapper().readValue(json, ContentNodeMessage.class);
	}

	private Map<String, Object> row(String externalId) {
		return jdbc.queryForMap("""
				SELECT kind, title, summary, description, license, updated_at,
				       raw -> 'meta' ->> 'cited_by_count' AS cites, raw -> 'meta' -> 'qid_hints' -> 0 ->> 'qid' AS hint
				FROM content_items WHERE source = 'openalex' AND external_id = ?""", externalId);
	}

	@Test
	void storesPapersWithTheirSourceFactsAndReplaysToTheSameRow() {
		String json = PAPER.formatted("900101", "\"Learning to store information.\"");
		writer.apply(message(json), json);
		var first = row("W900101");
		writer.apply(message(json), json);

		assertThat(row("W900101")).isEqualTo(first);
		assertThat(first).containsEntry("kind", "paper").containsEntry("license", "CC BY")
			.containsEntry("description", "Article (1997) by Sepp Hochreiter and Jürgen Schmidhuber")
			.containsEntry("cites", "138273").containsEntry("hint", "Q18599");

		jdbc.update("UPDATE content_items SET updated_at = '2026-01-01' WHERE external_id = 'W900101'");
		String changed = PAPER.formatted("900101", "null");
		writer.apply(message(changed), changed);
		assertThat(row("W900101").get("summary")).isNull();
		assertThat(row("W900101").get("updated_at").toString()).doesNotStartWith("2026-01-01");
	}

	@Test
	void rejectsWikipediaAndIncompleteNodes() {
		var wiki = new ContentNodeMessage("wikipedia", "1", "article", "X", null, null, "https://x", null, null, null,
				List.of());
		var noTitle = new ContentNodeMessage("openalex", "W1", "paper", " ", null, null, "https://x", null, null, null,
				List.of());
		var badKind = new ContentNodeMessage("openalex", "W1", "poem", "X", null, null, "https://x", null, null, null,
				List.of());
		for (var m : List.of(wiki, noTitle, badKind)) {
			assertThatThrownBy(() -> writer.apply(m, "{}")).isInstanceOf(IllegalArgumentException.class);
		}
	}

	@Test
	void consumesPapersFromKafka() {
		kafka.send("raw.content.openalex", "openalex:W900102", PAPER.formatted("900102", "null"));
		await().atMost(Duration.ofSeconds(30))
			.until(() -> jdbc.queryForObject("SELECT count(*) FROM content_items WHERE external_id = 'W900102'",
					Integer.class) == 1);
	}
}
