package dev.tangent.api.trail;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import java.util.UUID;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.concept.Concept;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;

/**
 * The ML service points at a closed port, so bridges stay pending and nothing calls out. Keep the
 * properties identical to BridgeIT's: each distinct set starts its own context with its own Kafka,
 * Postgres and Redis containers, and a third set of those timed out on the CI runner.
 */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class TrailRepositoryIT {

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	TrailRepository trails;

	@Autowired
	TrailController controller;

	private long concept(String title) {
		return jdbc.queryForObject("INSERT INTO concepts (title, summary) VALUES (?, 'x') RETURNING id", Long.class,
				title);
	}

	@Test
	void savedTrailKeepsItsStepsInOrder() {
		long a = concept("Saved A");
		long b = concept("Saved B");
		long c = concept("Saved C");

		UUID id = trails.save("Saved A", 1.5, List.of(a, c, b));

		var saved = trails.find(id).orElseThrow();
		assertThat(saved.path()).containsExactly(a, c, b);
		assertThat(saved.seed()).isEqualTo("Saved A");
		assertThat(saved.score()).isEqualTo(1.5);
		assertThat(trails.find(UUID.randomUUID())).isEmpty();
	}

	@Test
	void generatedTrailReopensByIdWithTheSameSteps() {
		long a = concept("Reopen A");
		long b = concept("Reopen B");
		long c = concept("Reopen C");
		jdbc.update("INSERT INTO concept_edges (src_id, dst_id, source, weight) VALUES (?, ?, 'clickstream', 0.6), (?, ?, 'clickstream', 0.4)", a, b, b, c);
		jdbc.update("INSERT INTO bridges (src_concept_id, dst_concept_id, text, model) VALUES (?, ?, 'A to B.', 't')",
				a, b);

		var made = controller.generate(new TrailController.GenerateRequest("Reopen A", 3), null);
		var again = controller.get(made.id());

		assertThat(again.steps().stream().map(Concept::id)).containsExactly(a, b, c);
		assertThat(again.steps()).isEqualTo(made.steps());
		assertThat(again.seed()).isEqualTo("Reopen A");
		assertThat(again.breakdown()).isNull();
		assertThat(again.bridges().getFirst().text()).isEqualTo("A to B.");
		assertThatThrownBy(() -> controller.get(UUID.randomUUID())).isInstanceOf(ResponseStatusException.class)
			.hasMessageContaining("404");
	}

	private long item(String source, String id, String kind, long concept, double confidence) {
		long content = jdbc.queryForObject("""
				INSERT INTO content_items (source, external_id, kind, title, url) VALUES (?, ?, ?, ?, 'https://x')
				RETURNING id""", Long.class, source, id, kind, "Item " + id);
		jdbc.update("INSERT INTO content_concepts (content_id, concept_id, confidence, method) VALUES (?, ?, ?, 'title')",
				content, concept, confidence);
		return content;
	}

	@Test
	void trailStepsCarryConfidentMediaOfTwoKinds() {
		long a = concept("Media A");
		long b = concept("Media B");
		long c = concept("Media C");
		jdbc.update("INSERT INTO concept_edges (src_id, dst_id, source, weight) VALUES (?, ?, 'clickstream', 0.6), (?, ?, 'clickstream', 0.4)", a, b, b, c);
		long video = item("youtube", "mv1", "video", a, 0.9);
		item("youtube", "mv2", "video", b, 0.95);
		long paper = item("openalex", "mp1", "paper", b, 0.7);
		item("met", "mo1", "object", c, 0.55); // below min-confidence: not shown
		item("wikipedia", "mw1", "article", c, 1.0); // the concept itself: never media

		var made = controller.generate(new TrailController.GenerateRequest("Media A", 3), null);

		assertThat(made.media()).extracting(m -> m == null ? null : m.contentId()).containsExactly(video, paper, null);
		assertThat(controller.get(made.id()).media()).isEqualTo(made.media());
	}
}
