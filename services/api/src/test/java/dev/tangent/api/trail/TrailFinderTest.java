package dev.tangent.api.trail;

import static org.assertj.core.api.Assertions.assertThat;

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
	void deadEndReturnsEmpty() {
		assertThat(new TrailFinder(graph, 3, 30).find(5, 3, Map.of(), 0.0)).isEmpty();
	}
}
