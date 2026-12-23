package dev.tangent.api.ingest;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.awaitility.Awaitility.await;

import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.media.Attachment;
import dev.tangent.api.media.MediaRepository;
import org.junit.jupiter.api.Test;
import org.springframework.dao.TransientDataAccessResourceException;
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

	@Autowired
	ContentLinkWriter links;

	@Autowired
	MediaRepository media;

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

	private long concept(String title) {
		return jdbc.queryForObject("""
				INSERT INTO concepts (title) VALUES (?)
				ON CONFLICT (title) DO UPDATE SET title = EXCLUDED.title RETURNING id""", Long.class, title);
	}

	private List<Map<String, Object>> linksOf(String externalId) {
		return jdbc.queryForList("""
				SELECT c.title, cc.method FROM content_concepts cc JOIN concepts c ON c.id = cc.concept_id
				JOIN content_items i ON i.id = cc.content_id WHERE i.external_id = ? ORDER BY c.title""", externalId);
	}

	@Test
	void hidesVideosNotConfirmedFor30DaysButNotPapers() {
		long c = concept("Refreshed (test)");
		for (String source : List.of("youtube", "openalex")) {
			String json = PAPER.formatted("900104", "null").replace("openalex", source)
				.replace("2026-12-14T00:00:00Z", Instant.now().minus(31, ChronoUnit.DAYS).toString());
			writer.apply(message(json), json);
			links.apply(new ContentLinkMessage(source, "W900104", List.of(new ContentLinkMessage.Link(c, 0.9, "title"))));
		}
		assertThat(media.candidates(List.of(c), 5, 0.5)).extracting(Attachment::source).containsExactly("openalex");

		String confirmed = PAPER.formatted("900104", "null").replace("openalex", "youtube")
			.replace("2026-12-14T00:00:00Z", Instant.now().toString());
		writer.apply(message(confirmed), confirmed);
		assertThat(media.candidates(List.of(c), 5, 0.5)).extracting(Attachment::source)
			.containsExactlyInAnyOrder("openalex", "youtube");
	}

	@Test
	void replacesLinkerLinksButKeepsTheSourcesOwn() {
		String json = PAPER.formatted("900103", "null");
		writer.apply(message(json), json);
		long lstm = concept("Long short-term memory");
		long rnn = concept("Recurrent neural network");
		long own = concept("Own link (test)");
		jdbc.update("""
				INSERT INTO content_concepts (content_id, concept_id, confidence, method)
				SELECT id, ?, 1, 'source' FROM content_items WHERE external_id = 'W900103'""", own);

		var first = new ContentLinkMessage("openalex", "W900103", List.of(
				new ContentLinkMessage.Link(lstm, 0.9, "title"), new ContentLinkMessage.Link(rnn, 0.6, "embedding"),
				new ContentLinkMessage.Link(-1, 0.9, "title")));
		assertThat(links.apply(first)).isEqualTo(2); // the unknown concept is dropped
		links.apply(new ContentLinkMessage("openalex", "W900103", List.of(new ContentLinkMessage.Link(lstm, 0.9, "title"))));

		assertThat(linksOf("W900103")).extracting(r -> r.get("title") + "/" + r.get("method"))
			.containsExactly("Long short-term memory/title", "Own link (test)/source");
	}

	@Test
	void aLinkBeforeItsItemIsRetriedAndMalformedOnesAreRejected() {
		assertThatThrownBy(() -> links.apply(new ContentLinkMessage("openalex", "W-missing", List.of())))
			.isInstanceOf(TransientDataAccessResourceException.class);
		assertThatThrownBy(() -> links.apply(new ContentLinkMessage(" ", "W1", List.of())))
			.isInstanceOf(IllegalArgumentException.class);
	}

	@Test
	void consumesLinksFromKafka() {
		String json = PAPER.formatted("900104", "null");
		writer.apply(message(json), json);
		long lstm = concept("Long short-term memory");
		kafka.send("content.linked", "openalex:W900104", """
				{"source":"openalex","external_id":"W900104","links":[{"concept_id":%d,"confidence":0.8,
				 "method":"title","similarity":0.77}],"linker":"test"}""".formatted(lstm));
		await().atMost(Duration.ofSeconds(30)).until(() -> linksOf("W900104").size() == 1);
	}
}
