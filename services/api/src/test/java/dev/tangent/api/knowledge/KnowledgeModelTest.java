package dev.tangent.api.knowledge;

import static dev.tangent.api.knowledge.Evidence.FINISHED;
import static dev.tangent.api.knowledge.Evidence.READ;
import static dev.tangent.api.knowledge.Evidence.SAYS_KNOWN;
import static dev.tangent.api.knowledge.Evidence.SAYS_NEW;
import static dev.tangent.api.knowledge.Evidence.SKIPPED;
import static dev.tangent.api.knowledge.Evidence.VIEWED;
import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import dev.tangent.api.trail.ConceptFeatures;
import dev.tangent.api.trail.ConceptGraph;
import dev.tangent.api.trail.Edge;
import org.junit.jupiter.api.Test;

class KnowledgeModelTest {

	private static Instant day(int d) {
		return Instant.parse("2026-12-01T00:00:00Z").plusSeconds(86_400L * d);
	}

	private static double direct(Map<Evidence, Instant> seen) {
		return KnowledgeModel.direct(seen).orElseThrow();
	}

	@Test
	void theLastAnswerCountsAndReadingSinceThenAddsToIt() {
		assertThat(direct(Map.of(SAYS_KNOWN, day(1)))).isEqualTo(0.9);
		assertThat(direct(Map.of(SAYS_KNOWN, day(1), SAYS_NEW, day(2)))).isEqualTo(0.1);
		assertThat(direct(Map.of(SAYS_KNOWN, day(3), SAYS_NEW, day(2)))).isEqualTo(0.9);

		double readSince = direct(Map.of(SAYS_NEW, day(1), READ, day(2)));
		assertThat(readSince).isBetween(0.4, 0.5);
		assertThat(direct(Map.of(SAYS_NEW, day(3), READ, day(2)))).isEqualTo(0.1); // read it, and says it's still new
	}

	@Test
	void theMoreTheyReadTheMoreTheyKnow() {
		double viewed = direct(Map.of(VIEWED, day(1)));
		double finished = direct(Map.of(VIEWED, day(1), FINISHED, day(1)));
		double read = direct(Map.of(VIEWED, day(1), FINISHED, day(1), READ, day(1)));
		assertThat(KnowledgeModel.PRIOR).isLessThan(viewed);
		assertThat(viewed).isLessThan(finished);
		assertThat(finished).isLessThan(read);
		assertThat(read).isLessThan(0.9); // less than someone who says so
	}

	@Test
	void aSkippedCardTeachesNothingUntilItIsSeenAgain() {
		assertThat(KnowledgeModel.direct(Map.of(VIEWED, day(1), SKIPPED, day(2), FINISHED, day(3)))).isEmpty();
		assertThat(KnowledgeModel.direct(Map.of(SKIPPED, day(2), VIEWED, day(4)))).isPresent();
		assertThat(direct(Map.of(SAYS_KNOWN, day(1), SKIPPED, day(2), VIEWED, day(2)))).isEqualTo(0.9);
		assertThat(KnowledgeModel.direct(Map.of())).isEmpty();
	}

	/**
	 * 1 (known) links to 2 (same subject), 3 (related) and 4 (unrelated); 5 (new to them) links to 6 (same
	 * subject). Vectors are unit length, so the first number is the similarity to 1.
	 */
	private static final Map<Long, float[]> VECTORS = Map.of(1L, new float[] { 1, 0, 0 }, 2L, unit(0.9, 1), 3L,
			unit(0.7, 1), 4L, unit(0.3, 1), 5L, new float[] { 0, 0, 1 }, 6L, new float[] { 0, 0, 1 });

	private static float[] unit(double x, int axis) {
		float[] v = { (float) x, 0, 0 };
		v[axis] = (float) Math.sqrt(1 - x * x);
		return v;
	}

	private static final ConceptGraph GRAPH = (id, limit) -> switch ((int) id) {
		case 1 -> List.of(new Edge(2, 0.5), new Edge(3, 0.3), new Edge(4, 0.2));
		case 5 -> List.of(new Edge(6, 1));
		default -> List.of();
	};

	private static final ConceptFeatures FEATURES = ids -> {
		var out = new HashMap<Long, ConceptFeatures.Features>();
		ids.forEach(id -> out.put(id, new ConceptFeatures.Features(VECTORS.get(id), null)));
		return out;
	};

	@Test
	void knowledgeSpreadsToCloseNeighboursInBothDirections() {
		var p = KnowledgeModel.spread(Map.of(1L, 0.9, 5L, 0.1), GRAPH, FEATURES);

		assertThat(p).containsEntry(1L, 0.9).containsEntry(5L, 0.1).doesNotContainKey(4L);
		assertThat(p.get(2L)).isGreaterThan(p.get(3L)).isBetween(0.4, 0.6);
		assertThat(p.get(3L)).isGreaterThan(KnowledgeModel.PRIOR);
		assertThat(p.get(6L)).isLessThan(KnowledgeModel.PRIOR);
	}

	@Test
	void whatTheySaidIsNotOverruledByNeighbours() {
		assertThat(KnowledgeModel.spread(Map.of(1L, 0.9, 2L, 0.1), GRAPH, FEATURES)).containsEntry(2L, 0.1);
	}

	@Test
	void theFrontierIsNewAndNextToWhatTheyKnow() {
		var next = KnowledgeModel.frontier(Map.of(1L, 0.9, 5L, 0.1), GRAPH, FEATURES, Map.of(), false, 10);
		assertThat(next).extracting(KnowledgeModel.Next::conceptId).containsExactly(3L); // 2 is nearly the same as 1
		assertThat(next).allMatch(n -> n.because() == 1L && n.pKnown() < 0.6);

		// They said 3 is new: a good next step. They have read 2: no longer one.
		var after = KnowledgeModel.frontier(Map.of(1L, 0.9, 2L, 0.5, 3L, 0.1), GRAPH, FEATURES, Map.of(), false, 10);
		assertThat(after).extracting(KnowledgeModel.Next::conceptId).containsExactly(3L);
		assertThat(KnowledgeModel.frontier(Map.of(), GRAPH, FEATURES, Map.of(), false, 10)).isEmpty();
		assertThat(KnowledgeModel.frontier(Map.of(5L, 0.1), GRAPH, FEATURES, Map.of(), false, 10)).isEmpty();
	}

	@Test
	void topicsCloseInMeaningAreFoundWithoutALinkButALinkedOneComesFirst() {
		// 7 is exactly as close to 1 as 3 is, but nothing leads there; 2 and 4 are too close and too far.
		var vectors = new HashMap<>(VECTORS);
		vectors.put(7L, unit(0.7, 2));
		ConceptFeatures features = ids -> {
			var out = new HashMap<Long, ConceptFeatures.Features>();
			ids.forEach(id -> out.put(id, new ConceptFeatures.Features(vectors.get(id), null)));
			return out;
		};
		var next = KnowledgeModel.frontier(Map.of(1L, 0.9), GRAPH, features, Map.of(1L, List.of(1L, 2L, 3L, 4L, 7L)), false, 10);

		assertThat(next).extracting(KnowledgeModel.Next::conceptId).startsWith(3L, 7L).doesNotContain(1L, 4L);
		assertThat(next.get(0).byMeaning()).isFalse(); // linked too, so found once
		assertThat(next.get(1).byMeaning()).isTrue();
		assertThat(next.get(1).because()).isEqualTo(1L);
	}

	@Test
	void whatReadersLikelyGoOnToOutranksWhatIsMerelyCloser() {
		var vectors = Map.of(1L, new float[] { 1, 0, 0 }, 7L, unit(0.72, 1), 8L, unit(0.70, 2));
		ConceptFeatures features = ids -> {
			var out = new HashMap<Long, ConceptFeatures.Features>();
			ids.forEach(id -> out.put(id, new ConceptFeatures.Features(vectors.get(id), null)));
			return out;
		};
		ConceptGraph none = (id, limit) -> List.of();
		var similar = Map.of(1L, List.of(8L, 7L));
		assertThat(KnowledgeModel.frontier(Map.of(1L, 0.9), none, features, similar, false, 10))
			.extracting(KnowledgeModel.Next::conceptId).containsExactly(7L, 8L);
		assertThat(KnowledgeModel.frontier(Map.of(1L, 0.9), none, features, similar, true, 10))
			.extracting(KnowledgeModel.Next::conceptId).containsExactly(8L, 7L);
	}

	@Test
	void oneFavouriteDoesNotFillTheFrontier() {
		// 1 has three equally close neighbours, 9 has one slightly further away.
		ConceptGraph graph = (id, limit) -> id == 1 ? List.of(new Edge(11, 1), new Edge(12, 1), new Edge(13, 1))
				: id == 9 ? List.of(new Edge(91, 1)) : List.of();
		var vectors = Map.of(1L, new float[] { 1, 0, 0 }, 11L, unit(0.75, 1), 12L, unit(0.75, 1), 13L, unit(0.75, 1), 9L,
				new float[] { 0, 0, 1 }, 91L, new float[] { 0, (float) Math.sqrt(1 - 0.62 * 0.62), 0.62f });
		ConceptFeatures features = ids -> {
			var out = new HashMap<Long, ConceptFeatures.Features>();
			ids.forEach(id -> out.put(id, new ConceptFeatures.Features(vectors.get(id), null)));
			return out;
		};
		var next = KnowledgeModel.frontier(Map.of(1L, 0.9, 9L, 0.9), graph, features, Map.of(), false, 2);
		assertThat(next).extracting(KnowledgeModel.Next::because).containsExactly(1L, 9L);
	}
}
