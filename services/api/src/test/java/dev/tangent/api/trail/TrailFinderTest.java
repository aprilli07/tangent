package dev.tangent.api.trail;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;

import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

class TrailFinderTest {

	// 1 -> {2 (strong), 3 (weak)}, 2 -> {4}, 3 -> {5}, 4 -> {1 (cycle back), 6}
	private final ConceptGraph graph = (id, limit) -> switch ((int) id) {
		case 1 -> List.of(new Edge(2, 0.9), new Edge(3, 0.1));
		case 2 -> List.of(new Edge(4, 1.0));
		case 3 -> List.of(new Edge(5, 1.0));
		case 4 -> List.of(new Edge(1, 0.8), new Edge(6, 0.2));
		default -> List.of();
	};

	@Test
	void followsStrongestPathWithoutRevisiting() {
		var best = new TrailFinder(graph, 3, 30).find(1, 4, Map.of(), 0.0);
		assertThat(best.getFirst().path()).containsExactly(1L, 2L, 4L, 6L);
	}

	@Test
	void knownConceptsArePenalized() {
		// The user already knows concept 2, so the weaker branch through 3 wins.
		var best = new TrailFinder(graph, 3, 30).find(1, 3, Map.of(2L, 1.0), 5.0);
		assertThat(best.getFirst().path()).containsExactly(1L, 3L, 5L);
	}

	@Test
	void mediaBonusFavoursAStepWithANewKind() {
		// 1 -> 2 is likelier, but 3 has a paper next to 1's video: a bonus of 2 nats outweighs ln(9).
		MediaKinds kinds = id -> id == 1 ? 0b001 : id == 3 ? 0b010 : id == 2 ? 0b001 : 0;
		var plain = new TrailFinder(graph, 3, 30).find(1, 3, Map.of(), 0.0);
		var mixed = new TrailFinder(graph, 3, 30).withMedia(kinds, 2.5, 2).find(1, 3, Map.of(), 0.0);
		assertThat(plain.getFirst().path()).containsExactly(1L, 2L, 4L);
		assertThat(mixed.getFirst().path()).containsExactly(1L, 3L, 5L);
		assertThat(mixed.getFirst().breakdown().media()).isEqualTo(2.5);
		// Once the trail has two kinds, further kinds earn nothing.
		var enough = new TrailFinder(graph, 3, 30).withMedia(id -> id == 1 ? 0b011 : 0b100, 2.5, 2).find(1, 3, Map.of(),
				0.0);
		assertThat(enough.getFirst().breakdown().media()).isZero();
	}

	@Test
	void deadEndReturnsEmpty() {
		assertThat(new TrailFinder(graph, 3, 30).find(5, 3, Map.of(), 0.0)).isEmpty();
	}

	// Embedding terms. Vectors are 2-D unit vectors at an angle from concept 1, so cos(angle) is
	// the similarity: 0° = identical, 90° = unrelated.
	private static float[] at(double degrees) {
		double r = Math.toRadians(degrees);
		return new float[] { (float) Math.cos(r), (float) Math.sin(r) };
	}

	private static TrailFinder scored(ConceptGraph g, Map<Long, float[]> vectors, TrailScoring scoring) {
		return scored(g, vectors, Map.of(), scoring);
	}

	private static TrailFinder scored(ConceptGraph g, Map<Long, float[]> vectors, Map<Long, String> categories,
			TrailScoring scoring) {
		ConceptFeatures lookup = ids -> {
			var out = new java.util.HashMap<Long, ConceptFeatures.Features>();
			ids.forEach(id -> {
				if (vectors.containsKey(id) || categories.containsKey(id)) {
					out.put(id, new ConceptFeatures.Features(vectors.get(id), categories.get(id)));
				}
			});
			return out;
		};
		return new TrailFinder(g, lookup, scoring, 3, 30);
	}

	// 1 -> {2 (popular, 70%), 3 (30%)}: edges alone pick 2.
	private final ConceptGraph fork = (id, limit) -> id == 1
			? List.of(new Edge(2, 0.7), new Edge(3, 0.3))
			: List.of();

	@Test
	void driftPenaltySteersAwayFromAnOffTopicStep() {
		// 2 is unrelated to the seed (cos 90° = 0); 3 stays close (cos 25° ≈ 0.91).
		var vectors = Map.of(1L, at(0), 2L, at(90), 3L, at(25));
		var drift = new TrailScoring(20, 0.7, 0, 0, 1, 0, 0);
		assertThat(scored(fork, vectors, TrailScoring.NONE).find(1, 2, Map.of(), 0).getFirst().path())
			.containsExactly(1L, 2L);
		var best = scored(fork, vectors, drift).find(1, 2, Map.of(), 0).getFirst();
		assertThat(best.path()).containsExactly(1L, 3L);
		assertThat(best.breakdown().drift()).isZero();
	}

	@Test
	void echoPenaltySteersAwayFromANearRepeat() {
		// 2 nearly repeats the seed (cos 5° ≈ 0.996); 3 is related but different (cos 35° ≈ 0.82).
		var vectors = Map.of(1L, at(0), 2L, at(5), 3L, at(35));
		var best = scored(fork, vectors, new TrailScoring(0, 0, 0, 20, 0.85, 0, 0)).find(1, 2, Map.of(), 0).getFirst();
		assertThat(best.path()).containsExactly(1L, 3L);
	}

	@Test
	void echoComparesWithEveryEarlierStepNotJustTheLast() {
		// 1 -> 2 -> {1-like 4, fresh 5}. 4 points back at the seed although it is far from 2.
		ConceptGraph chain = (id, limit) -> switch ((int) id) {
			case 1 -> List.of(new Edge(2, 1.0));
			case 2 -> List.of(new Edge(4, 0.7), new Edge(5, 0.3));
			default -> List.of();
		};
		var vectors = Map.of(1L, at(0), 2L, at(60), 4L, at(2), 5L, at(40));
		var best = scored(chain, vectors, new TrailScoring(0, 0, 0, 20, 0.85, 0, 0)).find(1, 3, Map.of(), 0).getFirst();
		assertThat(best.path()).containsExactly(1L, 2L, 5L);
	}

	@Test
	void surpriseRewardsEndingFarFromTheStart() {
		ConceptGraph even = (id, limit) -> id == 1 ? List.of(new Edge(2, 0.5), new Edge(3, 0.5)) : List.of();
		var vectors = Map.of(1L, at(0), 2L, at(20), 3L, at(50));
		var best = scored(even, vectors, new TrailScoring(0, 0, 0, 0, 1, 0, 2)).find(1, 2, Map.of(), 0).getFirst();
		assertThat(best.path()).containsExactly(1L, 3L);
		assertThat(best.breakdown().surprise()).isCloseTo(2 * (1 - Math.cos(Math.toRadians(50))), within(1e-6));
	}

	@Test
	void conceptsWithoutEmbeddingsScoreNeutral() {
		var best = scored(fork, Map.of(), new TrailScoring(20, 0.7, 0, 20, 0.85, 0, 2)).find(1, 2, Map.of(), 0).getFirst();
		assertThat(best.path()).containsExactly(1L, 2L);
		assertThat(best.score()).isCloseTo(Math.log(0.7), within(1e-9));
	}

	@Test
	void breakdownAddsUpToTheScore() {
		var vectors = Map.of(1L, at(0), 2L, at(80), 3L, at(3));
		for (var t : scored(fork, vectors, new TrailScoring(20, 0.7, 0, 20, 0.85, 0, 2)).find(1, 2, Map.of(), 0)) {
			var b = t.breakdown();
			assertThat(b.edges() + b.drift() + b.echo() + b.category() + b.novelty() + b.surprise()).isCloseTo(t.score(), within(1e-9));
			assertThat(b.drift()).isLessThanOrEqualTo(0);
			assertThat(b.echo()).isLessThanOrEqualTo(0);
		}
	}

	@Test
	void sameCategoryRunsCostMoreTheLongerTheyGet() {
		// Taylor Swift -> 10 (album) -> {11 album (60%), 12 song (40%)} -> {13 album (60%), 14 tour (40%)}
		ConceptGraph swift = (id, limit) -> switch ((int) id) {
			case 1 -> List.of(new Edge(10, 1.0));
			case 10 -> List.of(new Edge(11, 0.6), new Edge(12, 0.4));
			case 11, 12 -> List.of(new Edge(13, 0.6), new Edge(14, 0.4));
			default -> List.of();
		};
		var categories = Map.of(1L, "singer", 10L, "album", 11L, "album", 12L, "song", 13L, "album", 14L, "tour");
		var none = scored(swift, Map.of(), categories, TrailScoring.NONE).find(1, 4, Map.of(), 0).getFirst();
		assertThat(none.path()).containsExactly(1L, 10L, 11L, 13L);

		var best = scored(swift, Map.of(), categories, new TrailScoring(0, 0, 0, 0, 1, 1.5, 0))
			.find(1, 4, Map.of(), 0)
			.getFirst();
		assertThat(best.path()).containsExactly(1L, 10L, 12L, 13L); // album, song, album: no two in a row
		assertThat(best.breakdown().category()).isZero();
	}

	@Test
	void categoryRunLengthScalesThePenalty() {
		ConceptGraph line = (id, limit) -> id < 4 ? List.of(new Edge(id + 1, 1.0)) : List.of();
		var categories = Map.of(1L, "sultan", 2L, "sultan", 3L, "sultan", 4L, "sultan");
		var t = scored(line, Map.of(), categories, new TrailScoring(0, 0, 0, 0, 1, 1.0, 0)).find(1, 4, Map.of(), 0).getFirst();
		assertThat(t.breakdown().category()).isCloseTo(-(1 + 2 + 3), within(1e-9));
	}

	@Test
	void seedAnchorStopsAGradualClimbAwayFromTheSeed() {
		// 1 -> 2 -> {3 (popular, keeps climbing away), 4 (back toward the seed)}. Step 3 is close
		// enough to the plain mean of 1 and 2, but not once the seed holds most of the centroid.
		ConceptGraph ladder = (id, limit) -> switch ((int) id) {
			case 1 -> List.of(new Edge(2, 1.0));
			case 2 -> List.of(new Edge(3, 0.7), new Edge(4, 0.3));
			default -> List.of();
		};
		var vectors = Map.of(1L, at(0), 2L, at(40), 3L, at(60), 4L, at(25));
		var plain = scored(ladder, vectors, new TrailScoring(20, 0.7, 0, 0, 1, 0, 0)).find(1, 3, Map.of(), 0);
		assertThat(plain.getFirst().path()).containsExactly(1L, 2L, 3L);
		var anchored = scored(ladder, vectors, new TrailScoring(20, 0.7, 0.8, 0, 1, 0, 0)).find(1, 3, Map.of(), 0);
		assertThat(anchored.getFirst().path()).containsExactly(1L, 2L, 4L);
	}
}
