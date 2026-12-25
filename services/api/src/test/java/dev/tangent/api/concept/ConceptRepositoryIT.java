package dev.tangent.api.concept;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.trail.Edge;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;

/** Excluded concepts (graph hygiene, task 1.4) never reach search results or trails. Requires Docker. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest
class ConceptRepositoryIT {

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	ConceptRepository repo;

	@Autowired
	ConceptController controller;

	/** A 384-dim vector pointing mostly along axis {@code a}, tilted toward axis {@code b}. */
	private static String vec(int a, int b, double tilt) {
		return IntStream.range(0, 384)
			.mapToObj(i -> i == a ? String.valueOf(1 - tilt) : i == b ? String.valueOf(tilt) : "0")
			.collect(Collectors.joining(",", "[", "]"));
	}

	private long embedded(String title, String excludedReason, String vector) {
		long id = concept(title, excludedReason, 1, 1, 1);
		jdbc.update("UPDATE concepts SET embedding = ?::halfvec WHERE id = ?", vector, id);
		return id;
	}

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
	void wikidataEdgesFillInBehindClicks() {
		long seed = concept("Obscure Seed", null, 1, 1, 1);
		long clicked = concept("Obscure Clicked", null, 1, 1, 1);
		long both = concept("Obscure Both", null, 1, 1, 1);
		long factOnly = concept("Obscure Fact", null, 1, 1, 1);
		edge(seed, clicked, 0.6);
		edge(seed, both, 0.4);
		jdbc.update("""
				INSERT INTO concept_edges (src_id, dst_id, source, weight)
				VALUES (?, ?, 'wikidata', 0.5), (?, ?, 'wikidata', 0.3)""", seed, both, seed, factOnly);

		var edges = repo.neighbors(seed, 10);

		// Facts count half: 0.4 + 0.25 beats 0.6, and a fact alone still gives somewhere to go.
		assertThat(edges).extracting(Edge::dst).containsExactly(both, clicked, factOnly);
		assertThat(edges.getLast().weight()).isCloseTo(0.15, org.assertj.core.data.Offset.offset(1e-6));
	}

	@Test
	void searchAndSeedLookupSkipExcludedAndRankByClicksWithinWikipedia() {
		concept("Zebrafish Alfa", null, 1_000, 1_000, 10_000);
		concept("Zebrafish Beta", null, 50, 50, 900_000); // same similarity; many visits, little curiosity
		concept("Zebrafish Gamma", "date", 0, 0, 5_000_000);

		assertThat(repo.search("Zebrafish", 10)).extracting(r -> r.concept().title())
			.containsExactly("Zebrafish Alfa", "Zebrafish Beta");
		assertThat(repo.findByTitle("Zebrafish Gamma")).isEmpty();
		assertThat(repo.findByTitle("Zebrafish Alfa")).isPresent();
	}

	@Test
	void searchFindsPrefixesWhateverTheCaseThenTyposAndPlurals() {
		concept("Quokkafish Grand", null, 10, 10, 100);
		concept("Quokkafish", null, 5_000, 5_000, 100);
		concept("Quokkafish 100%_off", null, 1, 1, 1);
		concept("Small Quokkafish", null, 1, 1, 1);

		assertThat(repo.search("quokkaf", 10)).extracting(r -> r.concept().title()).startsWith("Quokkafish", "Quokkafish Grand");
		assertThat(repo.search("quokkafishes", 10)).extracting(r -> r.concept().title()).contains("Quokkafish");
		assertThat(repo.search("QUOKKAFISHs", 10)).extracting(r -> r.concept().title()).first().isEqualTo("Quokkafish");
		// LIKE wildcards in what the user typed are literal
		assertThat(repo.search("quokkafish 100%_", 10)).extracting(r -> r.concept().title()).first()
			.isEqualTo("Quokkafish 100%_off");
	}

	@Test
	void searchFindsOtherNamesAndSaysWhichOne() {
		long attack = concept("Zorbal infarction", null, 900, 900, 100);
		concept("Zorb Attack Grill", null, 5, 5, 100);
		long hidden = concept("Zorb list", "list", 900, 900, 100);
		for (var name : List.of("Zorb attack", "zorbal Infarction", "ZQ")) {
			jdbc.update("INSERT INTO concept_aliases VALUES (?, ?)", attack, name);
		}
		jdbc.update("INSERT INTO concept_aliases VALUES (?, 'Zorb attack')", hidden);

		var found = repo.search("zorb attack", 10);
		assertThat(found).extracting(r -> r.concept().title()).startsWith("Zorbal infarction", "Zorb Attack Grill")
			.doesNotContain("Zorb list").doesNotHaveDuplicates();
		assertThat(found.getFirst().otherName()).isEqualTo("Zorb attack");
		assertThat(repo.search("zorb atack", 10).getFirst().concept().title()).isIn("Zorbal infarction", "Zorb Attack Grill");
		assertThat(repo.search("zq", 10).getFirst().otherName()).isEqualTo("ZQ");
		assertThat(repo.search("zorbal infarction", 10).getFirst().otherName()).isNull(); // the title itself
	}

	@ParameterizedTest
	@CsvSource(delimiter = '|', nullValues = "-", textBlock = """
			true  | Hentai                    | Anime and manga pornography                          | -
			true  | Lolicon                   | Genre of sexualized young characters                 | -
			true  | Missionary position       | Sex position                                         | -
			true  | Some Actor                | American actress (born 1980)                         | Some Actor is an American pornographic film actress.
			true  | Erotic art                | Visual art created to incite sexual arousal          | -
			false | Same-sex marriage         | Marriage of persons of the same sex or gender        | -
			false | Bisexuality               | Sexual attraction to more than one gender            | -
			false | Syphilis                  | Sexually transmitted infection                       | -
			false | Destroyer                 | Type of warship intended to escort other larger ships | -
			false | Pornography (album)       | 1982 album by the Cure                               | Pornography is the fourth album by the Cure.
			false | Some Thriller             | 1992 American erotic thriller film                   | -
			false | Some Singer               | American singer (born 1970)                          | Some Singer sang with the New Pornographers.
			false | Nothing known             | -                                                    | -
			""")
	void adultTopicsAreToldApart(boolean adult, String title, String description, String summary) {
		assertThat(jdbc.queryForObject("SELECT is_adult(?, ?, ?)", Boolean.class, title, description, summary)).isEqualTo(adult);
	}

	@Test
	void adultTopicsStayOutOfOldTrailsAndTrends() {
		long fine = concept("Adultcheck Fine", null, 1, 1, 1);
		long adult = concept("Adultcheck Blocked", "adult", 1, 1, 1);
		long list = concept("Adultcheck List", "list", 1, 1, 1);

		assertThat(repo.findAllById(List.of(list, adult, fine))).extracting(Concept::id).containsExactly(list, fine);
		assertThat(repo.search("Adultcheck Blocked", 10)).extracting(r -> r.concept().id()).doesNotContain(adult);
	}

	@Test
	void similarReturnsNearestUsableConceptsByMeaning() {
		long seed = embedded("Similar Seed", null, vec(0, 1, 0.0));
		long close = embedded("Similar Close", null, vec(0, 1, 0.1));
		long far = embedded("Similar Far", null, vec(1, 0, 0.3));
		embedded("Similar Twin But Excluded", "list", vec(0, 1, 0.0));
		concept("Similar Not Embedded", null, 1, 1, 1);

		var result = controller.similar(seed, 10);

		assertThat(result).extracting(SimilarConcept::id).startsWith(close, far).doesNotContain(seed);
		assertThat(result).extracting(SimilarConcept::title)
			.doesNotContain("Similar Twin But Excluded", "Similar Not Embedded");
		assertThat(result.get(0).similarity()).isGreaterThan(0.95).isGreaterThan(result.get(1).similarity());
	}

	@Test
	void similarToSearchesAroundSeveralConceptsAtOnce() {
		long a = embedded("Around A", null, vec(40, 41, 0.0));
		long nearA = embedded("Around A Near", null, vec(40, 41, 0.1));
		long b = embedded("Around B", null, vec(42, 43, 0.0));
		long nearB = embedded("Around B Near", null, vec(42, 43, 0.1));
		embedded("Around B Twin But Excluded", "list", vec(42, 43, 0.0));
		long bare = concept("Around Bare", null, 1, 1, 1);

		assertThat(repo.similarTo(java.util.List.of(a, b, bare), 1)).isEqualTo(
				java.util.Map.of(a, java.util.List.of(nearA), b, java.util.List.of(nearB)));
		assertThat(repo.similarTo(java.util.List.of(), 5)).isEmpty();
	}

	@Test
	void similarDistinguishesUnknownFromNotYetEmbedded() {
		long bare = concept("Similar Bare", null, 1, 1, 1);
		assertThatThrownBy(() -> controller.similar(bare, 5)).isInstanceOf(ResponseStatusException.class)
			.hasMessageContaining("409");
		assertThatThrownBy(() -> controller.similar(987_654_321L, 5)).isInstanceOf(ResponseStatusException.class)
			.hasMessageContaining("404");
	}

	@Test
	void featuresDecodeVectorsAndCategoriesForTrailScoring() {
		long album = embedded("Features Album", null, vec(3, 4, 0.25));
		jdbc.update("UPDATE concepts SET category = 'album' WHERE id = ?", album);
		long bare = concept("Features Bare", null, 1, 1, 1);

		var features = repo.features(java.util.List.of(album, bare, 987_654_322L));

		assertThat(features).containsOnlyKeys(album, bare); // unknown ids are left out
		var f = features.get(album);
		assertThat(f.category()).isEqualTo("album");
		assertThat(f.vector()).hasSize(384);
		// [0.75 on axis 3, 0.25 on axis 4] normalized to unit length
		double norm = Math.hypot(0.75, 0.25);
		assertThat((double) f.vector()[3]).isCloseTo(0.75 / norm, org.assertj.core.data.Offset.offset(1e-3));
		assertThat((double) f.vector()[4]).isCloseTo(0.25 / norm, org.assertj.core.data.Offset.offset(1e-3));
		assertThat(features.get(bare).vector()).isNull();
		assertThat(features.get(bare).category()).isNull();
	}

	@Autowired
	GraphSnapshotLoader snapshots;

	@Test
	void inMemorySnapshotServesTheSameGraphAndFeaturesAsPostgres() {
		long a = embedded("Snapshot A", null, vec(10, 11, 0.2));
		long b = embedded("Snapshot B", null, vec(11, 12, 0.3));
		long c = embedded("Snapshot C", null, vec(12, 10, 0.1));
		long hidden = embedded("Snapshot Hidden", "list", vec(10, 12, 0.5));
		jdbc.update("UPDATE concepts SET category = 'album' WHERE id IN (?, ?)", a, c);
		edge(a, b, 0.5);
		edge(a, c, 0.5); // tie: both paths break it by id
		edge(a, hidden, 0.9);
		edge(b, c, 1.0);
		edge(c, a, 1.0);

		var memory = snapshots.reload();
		assertThat(jdbc.queryForObject("SELECT pg_prewarm('concepts_embedding_hnsw', 'read')", Long.class)).isPositive();

		var ids = jdbc.queryForList("SELECT id FROM concepts WHERE excluded_reason IS NULL", Long.class);
		for (long id : ids) {
			assertThat(memory.neighbors(id, 30)).as("neighbors of %d", id).isEqualTo(repo.neighbors(id, 30));
		}
		var fromDb = repo.features(ids);
		var fromMemory = memory.features(ids);
		assertThat(fromMemory.keySet()).isEqualTo(fromDb.keySet());
		fromDb.forEach((id, f) -> {
			assertThat(fromMemory.get(id).category()).isEqualTo(f.category());
			assertThat(fromMemory.get(id).vector()).as("vector of %d", id).isEqualTo(f.vector());
		});
		assertThat(memory.neighbors(hidden, 30)).isEmpty();
		assertThat(memory.features(java.util.List.of(hidden))).isEmpty();

		var scoring = new dev.tangent.api.trail.TrailScoring(20, 0.7, 0.5, 20, 0.85, 1.5, 2);
		var viaMemory = new dev.tangent.api.trail.TrailFinder(memory, memory, scoring, 6, 30).find(a, 3, java.util.Map.of(), 0);
		var viaDb = new dev.tangent.api.trail.TrailFinder(repo, repo, scoring, 6, 30).find(a, 3, java.util.Map.of(), 0);
		assertThat(viaMemory).isEqualTo(viaDb).isNotEmpty();
	}
}
