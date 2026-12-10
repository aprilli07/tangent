package dev.tangent.api.trail;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Beam search for a trail of {@code length} concepts starting at {@code start}.
 *
 * <p>Score of a path = sum over hops of log(normalized edge weight) (coherence: steps people
 * actually take) minus a penalty for concepts the user already knows (novelty). Surprise
 * (start-to-end embedding distance) and interest match are added by the ML service when it
 * reranks candidate trails; this class stays pure and fast so it can run per request.
 */
public class TrailFinder {

	private final ConceptGraph graph;
	private final int beamWidth;
	private final int maxNeighbors;

	public TrailFinder(ConceptGraph graph, int beamWidth, int maxNeighbors) {
		this.graph = graph;
		this.beamWidth = beamWidth;
		this.maxNeighbors = maxNeighbors;
	}

	public record Scored(List<Long> path, double score) {
	}

	/**
	 * @param known concept id -> probability the user already knows it (missing = 0)
	 * @param knownPenalty how much to subtract per hop, scaled by p(known)
	 * @return up to {@code beamWidth} complete trails, best first; empty if the graph dead-ends
	 */
	public List<Scored> find(long start, int length, Map<Long, Double> known, double knownPenalty) {
		if (length < 2) {
			throw new IllegalArgumentException("A trail needs at least 2 concepts");
		}
		Map<Long, List<Edge>> cache = new HashMap<>();
		List<Scored> beam = List.of(new Scored(List.of(start), 0.0));

		for (int step = 1; step < length; step++) {
			List<Scored> next = new ArrayList<>();
			for (Scored partial : beam) {
				long tail = partial.path().getLast();
				List<Edge> edges = cache.computeIfAbsent(tail, id -> graph.neighbors(id, maxNeighbors));
				double total = edges.stream().mapToDouble(Edge::weight).sum();
				if (total <= 0) {
					continue;
				}
				Set<Long> visited = new HashSet<>(partial.path());
				for (Edge e : edges) {
					if (visited.contains(e.dst()) || e.weight() <= 0) {
						continue;
					}
					double coherence = Math.log(e.weight() / total);
					double novelty = -knownPenalty * known.getOrDefault(e.dst(), 0.0);
					List<Long> path = new ArrayList<>(partial.path());
					path.add(e.dst());
					next.add(new Scored(List.copyOf(path), partial.score() + coherence + novelty));
				}
			}
			if (next.isEmpty()) {
				return List.of();
			}
			next.sort(Comparator.comparingDouble(Scored::score).reversed());
			beam = next.subList(0, Math.min(beamWidth, next.size()));
		}
		return beam;
	}
}
