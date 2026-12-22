package dev.tangent.api.feed;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.knowledge.KnowledgeModel;
import dev.tangent.api.trail.ConceptFeatures;
import dev.tangent.api.trail.TrailBuilder;

/**
 * What the ranker knows about a trail. Worked out here for both training (saved in feed_lists) and
 * ranking, so the two can't differ. The names are shared with services/ml/tangent_ml/ranker; one
 * that can't be worked out is left out.
 */
final class TrailFeatures {

	private TrailFeatures() {
	}

	/** The same for every reader. */
	static Map<String, Double> ofTrail(TrailBuilder.Built built, List<Concept> steps, ConceptFeatures vectors) {
		var out = new HashMap<String, Double>();
		var path = built.path();
		double hops = path.size() - 1;
		var b = built.breakdown();
		out.put("clicks", b.edges() / hops);
		out.put("drift", b.drift() / hops);
		out.put("echo", b.echo() / hops);
		out.put("same_kind", b.category() / hops);
		var ends = vectors.features(List.of(path.getFirst(), path.getLast()));
		double similarity = similarity(ends.get(path.getFirst()), ends.get(path.getLast()));
		if (!Double.isNaN(similarity)) {
			out.put("surprise", 1 - similarity);
		}
		out.put("media_kinds", (double) built.media().stream().filter(Objects::nonNull).map(m -> m.kind()).distinct().count());
		out.put("media_share", built.media().stream().filter(Objects::nonNull).count() / (double) path.size());
		out.put("seed_popularity", Math.log10(1 + steps.getFirst().pageviews30d()));
		out.put("popularity", steps.stream().mapToDouble(c -> Math.log10(1 + c.pageviews30d())).average().orElse(0));
		return out;
	}

	/**
	 * With what depends on the reader.
	 *
	 * @param direct what they are known to know; empty if signed out
	 * @param familiar that and the estimates around it
	 * @param interested whether the topic belongs to one of their interests
	 * @param frontier whether it was chosen because of something they know
	 */
	static Map<String, Double> forReader(Map<String, Double> ofTrail, List<Long> path, Map<Long, Double> direct,
			Map<Long, Double> familiar, boolean interested, boolean frontier, Map<Long, ConceptFeatures.Features> vectors) {
		var out = new HashMap<>(ofTrail);
		out.put("novelty", 1 - path.stream().mapToDouble(id -> familiar.getOrDefault(id, 0.0)).average().orElse(0));
		out.put("seed_familiarity", familiar.getOrDefault(path.getFirst(), 0.0));
		out.put("interest", interested ? 1.0 : 0.0);
		out.put("frontier", frontier ? 1.0 : 0.0);
		var seed = vectors.get(path.getFirst());
		direct.entrySet()
			.stream()
			.filter(e -> e.getValue() >= KnowledgeModel.PRIOR)
			.mapToDouble(e -> similarity(seed, vectors.get(e.getKey())))
			.filter(s -> !Double.isNaN(s))
			.max()
			.ifPresent(s -> out.put("closest_known", s));
		return out;
	}

	private static double similarity(ConceptFeatures.Features a, ConceptFeatures.Features b) {
		if (a == null || b == null || a.vector() == null || b.vector() == null) {
			return Double.NaN;
		}
		double s = 0;
		for (int i = 0; i < a.vector().length; i++) {
			s += a.vector()[i] * b.vector()[i];
		}
		return s;
	}
}
