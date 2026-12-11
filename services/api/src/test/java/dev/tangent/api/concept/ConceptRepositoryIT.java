package dev.tangent.api.concept;

import static org.assertj.core.api.Assertions.assertThat;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.trail.Edge;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;

/** Excluded concepts (graph hygiene, task 1.4) never reach search results or trails. Requires Docker. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest
class ConceptRepositoryIT {

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	ConceptRepository repo;

	private long concept(String title, String excludedReason, long inLink, long outLink, long visits) {
		return jdbc.queryForObject("""
				INSERT INTO concepts (title, excluded_reason, in_link_30d, out_link_30d, pageviews_30d, summary)
				VALUES (?, ?, ?, ?, ?, 'x') RETURNING id
				""", Long.class, title, excludedReason, inLink, outLink, visits);
	}

	private void edge(long src, long dst, double weight) {
		jdbc.update("INSERT INTO concept_edges (src_id, dst_id, source, weight) VALUES (?, ?, 'clickstream', ?)", src,
				dst, weight);
	}

	@Test
	void neighborsSkipExcludedConcepts() {
		long seed = concept("Hygiene Seed", null, 10, 10, 10);
		long good = concept("Hygiene Good Neighbor", null, 10, 10, 10);
		long list = concept("List of hygiene things", "list", 10, 10, 10);
		long date = concept("1066", "date", 10, 10, 10);
		edge(seed, list, 0.5);
		edge(seed, date, 0.3);
		edge(seed, good, 0.2);

		assertThat(repo.neighbors(seed, 10)).extracting(Edge::dst).containsExactly(good);
	}

	@Test
	void searchAndSeedLookupSkipExcludedAndRankByClicksWithinWikipedia() {
		concept("Zebrafish Alfa", null, 1_000, 1_000, 10_000);
		concept("Zebrafish Beta", null, 50, 50, 900_000); // same similarity; many visits, little curiosity
		concept("Zebrafish Gamma", "date", 0, 0, 5_000_000);

		assertThat(repo.search("Zebrafish", 10)).extracting(Concept::title)
			.containsExactly("Zebrafish Alfa", "Zebrafish Beta");
		assertThat(repo.findByTitle("Zebrafish Gamma")).isEmpty();
		assertThat(repo.findByTitle("Zebrafish Alfa")).isPresent();
	}
}
