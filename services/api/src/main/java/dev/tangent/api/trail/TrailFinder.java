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
 * <p>Each hop scores:
 * <ul>
 * <li><b>edges</b>: log of the link's share of clicks out of the current concept (steps people take);
 * <li><b>drift</b>: minus a cost when the step strays from the centroid of the steps before it, so
 * {@code Silk Road → … → Blackberry → BlackBerry} loses to a trail that stays on the subject;
 * <li><b>echo</b>: minus a cost when the step nearly repeats an earlier one ({@code Penis → Human penis});
 * <li><b>category</b>: minus a cost when the step is the same kind of thing as the one before, growing
 * with the run, so {@code Taylor Swift → album → album → album} loses to a trail that moves;
 * <li><b>novelty</b>: minus a cost for concepts the user already knows.
 * </ul>
 * A complete trail also earns a <b>surprise</b> bonus for ending far from where it began. Drift
 * and echo pull in opposite directions, which is the point: together they keep a step on topic
 * without repeating it. Interest match is added by the ML service when it reranks candidate
 * trails; this class stays pure and fast so it can run per request.
 */
public class TrailFinder {

	private final ConceptGraph graph;
	private final ConceptFeatures features;
	private final TrailScoring scoring;
	private final int beamWidth;
	private final int maxNeighbors;
	private MediaKinds media = MediaKinds.NONE;
	private double mediaBonus;
	private int mediaKinds;

	public TrailFinder(ConceptGraph graph, ConceptFeatures features, TrailScoring scoring, int beamWidth,
			int maxNeighbors) {
		this.graph = graph;
		this.features = features;
		this.scoring = scoring;
		this.beamWidth = beamWidth;
		this.maxNeighbors = maxNeighbors;
	}

	/**
	 * Rewards a step that brings a kind of media the trail doesn't have yet, until it has
	 * {@code minKinds}: {@code bonus} per new kind, in the same nats as the edge term.
	 */
	public TrailFinder withMedia(MediaKinds kinds, double bonus, int minKinds) {
		this.media = kinds;
		this.mediaBonus = bonus;
		this.mediaKinds = minKinds;
		return this;
	}

	private double mediaBonus(List<Long> path, long next) {
		if (mediaBonus == 0) {
			return 0;
		}
		int have = 0;
		for (long id : path) {
			have |= media.kinds(id);
		}
		int missing = mediaKinds - Integer.bitCount(have);
		return missing <= 0 ? 0 : mediaBonus * Math.min(missing, Integer.bitCount(media.kinds(next) & ~have));
	}

	/** Edge weights only, no features. */
	public TrailFinder(ConceptGraph graph, int beamWidth, int maxNeighbors) {
		this(graph, ConceptFeatures.NONE, TrailScoring.NONE, beamWidth, maxNeighbors);
	}

	/** How a trail's score adds up; {@code total()} is what the beam ranks by. */
	public record Breakdown(double edges, double drift, double echo, double category, double novelty,
			double surprise, double media) {

		static final Breakdown ZERO = new Breakdown(0, 0, 0, 0, 0, 0, 0);

		public double total() {
			return edges + drift + echo + category + novelty + surprise + media;
		}

		Breakdown plus(Breakdown d) {
			return new Breakdown(edges + d.edges, drift + d.drift, echo + d.echo, category + d.category,
					novelty + d.novelty, surprise + d.surprise, media + d.media);
		}
	}

	public record Scored(List<Long> path, Breakdown breakdown) {

		public double score() {
			return breakdown.total();
		}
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
		Map<Long, List<Edge>> edgeCache = new HashMap<>();
		Map<Long, ConceptFeatures.Features> featureCache = new HashMap<>();
		boolean useFeatures = scoring.driftWeight() > 0 || scoring.echoWeight() > 0
				|| scoring.categoryWeight() > 0 || scoring.surpriseWeight() > 0;
		if (useFeatures) {
			featureCache.putAll(features.features(List.of(start)));
		}
		List<Scored> beam = List.of(new Scored(List.of(start), Breakdown.ZERO));

		for (int step = 1; step < length; step++) {
			boolean last = step == length - 1;
			for (Scored partial : beam) {
				edgeCache.computeIfAbsent(partial.path().getLast(), id -> graph.neighbors(id, maxNeighbors));
			}
			if (useFeatures) {
				loadFeatures(beam, edgeCache, featureCache);
			}
			List<Scored> next = new ArrayList<>();
			for (Scored partial : beam) {
				List<Edge> edges = edgeCache.get(partial.path().getLast());
				double total = edges.stream().mapToDouble(Edge::weight).sum();
				if (total <= 0) {
					continue;
				}
				Set<Long> visited = new HashSet<>(partial.path());
				TrailShape shape = useFeatures ? TrailShape.of(partial.path(), featureCache, scoring.seedAnchor())
						: TrailShape.EMPTY;
				for (Edge e : edges) {
					if (visited.contains(e.dst()) || e.weight() <= 0) {
						continue;
					}
					var f = featureCache.get(e.dst());
					float[] v = f == null ? null : f.vector();
					var hop = new Breakdown(
							Math.log(e.weight() / total),
							-scoring.driftWeight() * Math.max(0, scoring.driftFloor() - shape.centroidSimilarity(v)),
							-scoring.echoWeight() * Math.max(0, shape.closestSimilarity(v) - scoring.echoCeiling()),
							-scoring.categoryWeight() * shape.categoryRun(f == null ? null : f.category()),
							-knownPenalty * known.getOrDefault(e.dst(), 0.0),
							last ? scoring.surpriseWeight() * (1 - shape.startSimilarity(v)) : 0,
							mediaBonus(partial.path(), e.dst()));
					List<Long> path = new ArrayList<>(partial.path());
					path.add(e.dst());
					next.add(new Scored(List.copyOf(path), partial.breakdown().plus(hop)));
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

	/** One batched lookup per beam step for every candidate not seen yet. */
	private void loadFeatures(List<Scored> beam, Map<Long, List<Edge>> edgeCache,
			Map<Long, ConceptFeatures.Features> cache) {
		Set<Long> missing = new HashSet<>();
		for (Scored partial : beam) {
			for (Edge e : edgeCache.get(partial.path().getLast())) {
				if (!cache.containsKey(e.dst())) {
					missing.add(e.dst());
				}
			}
		}
		if (!missing.isEmpty()) {
			cache.putAll(features.features(missing));
			for (Long id : missing) {
				cache.putIfAbsent(id, null); // remember "nothing known" so it isn't asked for again
			}
		}
	}

	/**
	 * What the scorer needs to know about a partial trail. Steps without an embedding are skipped; a
	 * candidate without one scores neutral (no cost or bonus). {@code tailCategory} and
	 * {@code tailRun} describe the run of same-category steps at the end of the trail.
	 */
	private record TrailShape(float[] start, float[] centroid, List<float[]> steps, String tailCategory,
			int tailRun) {

		static final TrailShape EMPTY = new TrailShape(null, null, List.of(), null, 0);

		static TrailShape of(List<Long> path, Map<Long, ConceptFeatures.Features> cache, double seedAnchor) {
			String tailCategory = category(cache.get(path.getLast()));
			int run = 0;
			if (tailCategory != null) {
				for (int i = path.size() - 1; i >= 0 && tailCategory.equals(category(cache.get(path.get(i)))); i--) {
					run++;
				}
			}
			List<float[]> steps = path.stream()
				.map(cache::get)
				.filter(f -> f != null && f.vector() != null)
				.map(ConceptFeatures.Features::vector)
				.toList();
			if (steps.isEmpty()) {
				return new TrailShape(null, null, List.of(), tailCategory, run);
			}
			var first = cache.get(path.getFirst());
			float[] start = first == null ? null : first.vector();
			float[] mean = new float[steps.getFirst().length];
			for (float[] v : steps) {
				for (int i = 0; i < mean.length; i++) {
					mean[i] += v[i] / steps.size();
				}
			}
			float[] centroid = mean;
			if (start != null && seedAnchor > 0) {
				centroid = new float[mean.length];
				for (int i = 0; i < mean.length; i++) {
					centroid[i] = (float) (seedAnchor * start[i] + (1 - seedAnchor) * mean[i]);
				}
			}
			return new TrailShape(start, normalize(centroid), steps, tailCategory, run);
		}

		private static String category(ConceptFeatures.Features f) {
			return f == null ? null : f.category();
		}

		/** How many steps in a row already share this category (0 if it differs or is unknown). */
		int categoryRun(String category) {
			return category != null && category.equals(tailCategory) ? tailRun : 0;
		}

		/** Similarity to the centroid of the earlier steps; 1 (no cost) when unknown. */
		double centroidSimilarity(float[] v) {
			return v == null || centroid == null ? 1 : dot(v, centroid);
		}

		/** Similarity to the closest earlier step; 0 (no cost) when unknown. */
		double closestSimilarity(float[] v) {
			if (v == null) {
				return 0;
			}
			double best = 0;
			for (float[] s : steps) {
				best = Math.max(best, dot(v, s));
			}
			return best;
		}

		/** Similarity to the first step; 1 (no bonus) when unknown. */
		double startSimilarity(float[] v) {
			return v == null || start == null ? 1 : dot(v, start);
		}
	}

	static float[] normalize(float[] v) {
		double norm = Math.sqrt(dot(v, v));
		if (norm == 0) {
			return v;
		}
		float[] out = new float[v.length];
		for (int i = 0; i < v.length; i++) {
			out[i] = (float) (v[i] / norm);
		}
		return out;
	}

	static double dot(float[] a, float[] b) {
		double s = 0;
		for (int i = 0; i < a.length; i++) {
			s += a[i] * b[i];
		}
		return s;
	}
}
