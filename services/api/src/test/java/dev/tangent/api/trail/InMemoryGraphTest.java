package dev.tangent.api.trail;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.within;

import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

class InMemoryGraphTest {

	private static short[] half(float... v) {
		short[] out = new short[v.length];
		for (int i = 0; i < v.length; i++) {
			out[i] = Float.floatToFloat16(v[i]);
		}
		return out;
	}

	@Test
	void packsEdgesPerSourceInArrivalOrderEvenWhenSourcesArriveOutOfOrder() {
		var g = new InMemoryGraph.Builder(2, 30)
			.node(10, null, null).node(20, null, null).node(30, null, null)
			.edge(30, 10, 0.9).edge(30, 20, 0.1) // source 30 first
			.edge(10, 20, 0.7).edge(10, 30, 0.3)
			.build();

		assertThat(g.nodeCount()).isEqualTo(3);
		assertThat(g.edgeCount()).isEqualTo(4);
		assertThat(g.neighbors(10, 30)).containsExactly(new Edge(20, 0.7), new Edge(30, 0.3));
		assertThat(g.neighbors(30, 30)).containsExactly(new Edge(10, 0.9), new Edge(20, 0.1));
		assertThat(g.neighbors(20, 30)).isEmpty();
		assertThat(g.neighbors(10, 1)).containsExactly(new Edge(20, 0.7));
		assertThat(g.neighbors(999, 30)).isEmpty();
		assertThat(g.neighbors(-1, 30)).isEmpty();
	}

	@Test
	void capsEdgesPerSourceAndDropsEdgesToUnknownConcepts() {
		var b = new InMemoryGraph.Builder(2, 2).node(1, null, null).node(2, null, null).node(3, null, null).node(4, null, null);
		b.edge(1, 2, 0.5).edge(1, 99, 0.4).edge(1, 3, 0.3).edge(1, 4, 0.2); // 99 is excluded/unknown
		var g = b.build();
		assertThat(g.neighbors(1, 30)).extracting(Edge::dst).containsExactly(2L, 3L);
		assertThat(b.droppedEdges()).isEqualTo(1);
	}

	@Test
	void rejectsSourcesThatAreNotContiguous() {
		var b = new InMemoryGraph.Builder(2, 30).node(1, null, null).node(2, null, null);
		b.edge(1, 2, 0.5).edge(2, 1, 0.5);
		assertThatThrownBy(() -> b.edge(1, 2, 0.1)).isInstanceOf(IllegalStateException.class);
	}

	@Test
	void featuresWidenHalfPrecisionAndNormalize() {
		var g = new InMemoryGraph.Builder(2, 30)
			.node(1, half(3, 4), "album")
			.node(2, null, "song")
			.build();
		var f = g.features(List.of(1L, 2L, 3L));
		assertThat(f).containsOnlyKeys(1L, 2L);
		assertThat((double) f.get(1L).vector()[0]).isCloseTo(0.6, within(1e-3));
		assertThat((double) f.get(1L).vector()[1]).isCloseTo(0.8, within(1e-3));
		assertThat(f.get(1L).category()).isEqualTo("album");
		assertThat(f.get(2L).vector()).isNull();
		assertThat(f.get(2L).category()).isEqualTo("song");
	}

	@Test
	void trailsMatchTheSameGraphServedAnotherWay() {
		// 1 -> {2, 3}, 2 -> {4, 5}, 3 -> {5}, 4 -> {6}, 5 -> {6}; categories make 2 and 4 both "album".
		Map<Long, List<Edge>> edges = Map.of(
				1L, List.of(new Edge(2, 0.6), new Edge(3, 0.4)),
				2L, List.of(new Edge(4, 0.7), new Edge(5, 0.3)),
				3L, List.of(new Edge(5, 1.0)),
				4L, List.of(new Edge(6, 1.0)),
				5L, List.of(new Edge(6, 1.0)));
		Map<Long, String> cats = Map.of(1L, "singer", 2L, "album", 3L, "tour", 4L, "album", 5L, "song", 6L, "label");
		var b = new InMemoryGraph.Builder(2, 30);
		for (long id = 1; id <= 6; id++) {
			b.node(id, half((float) Math.cos(id * 0.3), (float) Math.sin(id * 0.3)), cats.get(id));
		}
		edges.keySet().stream().sorted().forEach(src -> edges.get(src).forEach(e -> b.edge(src, e.dst(), e.weight())));
		var memory = b.build();

		ConceptGraph lambdaGraph = (id, limit) -> edges.getOrDefault(id, List.of()).stream().limit(limit).toList();
		ConceptFeatures lambdaFeatures = memory; // same features, so only the graph path differs
		var scoring = new TrailScoring(20, 0.7, 0.5, 20, 0.85, 1.5, 2);

		var fromMemory = new TrailFinder(memory, memory, scoring, 6, 30).find(1, 4, Map.of(), 0);
		var fromLambda = new TrailFinder(lambdaGraph, lambdaFeatures, scoring, 6, 30).find(1, 4, Map.of(), 0);
		assertThat(fromMemory).isEqualTo(fromLambda);
	}
}
