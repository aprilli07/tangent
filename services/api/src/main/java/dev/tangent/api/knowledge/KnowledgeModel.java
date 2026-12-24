package dev.tangent.api.knowledge;

import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.OptionalDouble;
import java.util.Set;

import dev.tangent.api.trail.ConceptFeatures;
import dev.tangent.api.trail.ConceptGraph;

/**
 * How likely a person is to know a concept ({@code p_known}). Pure functions: the numbers are
 * judgement calls until there are enough people to fit them to.
 *
 * <ol>
 * <li>{@link #direct} reads it off what they said and did with that concept;
 * <li>{@link #spread} carries some of it to closely related concepts: someone who knows Probability
 * more likely knows Randomness, and someone new to the Halting problem less likely knows Computability;
 * <li>{@link #frontier} finds what lies just beyond: probably new, next to things they know.
 * </ol>
 */
public final class KnowledgeModel {

	/** With nothing to go on. Concepts are mostly unfamiliar, but the ones people meet here are popular. */
	public static final double PRIOR = 0.2;

	/** People misjudge what they know, so neither answer is taken as certain. */
	static final double SAID_KNOWN = 0.9;
	static final double SAID_NEW = 0.1;

	/** The share of what's left to know that each of these teaches. */
	static final double VIEWED_TEACHES = 0.15;
	static final double FINISHED_TEACHES = 0.2;
	static final double READ_TEACHES = 0.4;

	/** Summaries this similar are unrelated / as good as the same subject (linked pairs: median 0.61). */
	private static final double UNRELATED = 0.55;
	private static final double SAME = 0.85;

	/** How much of a concept's evidence reaches a neighbour on the same subject, in log-odds. */
	private static final double PASS_ON = 0.4;
	/** Neighbours alone never settle it, however many: estimates stay between 0.05 and 0.53. */
	private static final double MAX_SHIFT = 1.5;

	private static final int NEIGHBORS = 30;

	private KnowledgeModel() {
	}

	/**
	 * From the last time each kind of evidence was seen. What they said last is the starting point; what
	 * they read since then adds to it. A card swiped away wasn't read, whether or not the trail was finished.
	 *
	 * @return empty if nothing here says anything (only a skip, say)
	 */
	public static OptionalDouble direct(Map<Evidence, Instant> seen) {
		Instant known = seen.getOrDefault(Evidence.SAYS_KNOWN, Instant.MIN);
		Instant fresh = seen.getOrDefault(Evidence.SAYS_NEW, Instant.MIN);
		Instant said = known.isBefore(fresh) ? fresh : known;
		double p = said == Instant.MIN ? PRIOR : said.equals(known) ? SAID_KNOWN : SAID_NEW;
		boolean any = said != Instant.MIN;

		Instant viewed = seen.getOrDefault(Evidence.VIEWED, Instant.MIN);
		if (viewed.isAfter(said) && viewed.isAfter(seen.getOrDefault(Evidence.SKIPPED, Instant.MIN))) {
			any = true;
			p += (1 - p) * VIEWED_TEACHES;
			if (seen.getOrDefault(Evidence.FINISHED, Instant.MIN).isAfter(said)) {
				p += (1 - p) * FINISHED_TEACHES;
			}
		}
		if (seen.getOrDefault(Evidence.READ, Instant.MIN).isAfter(said)) {
			any = true;
			p += (1 - p) * READ_TEACHES;
		}
		return any ? OptionalDouble.of(p) : OptionalDouble.empty();
	}

	/** {@code direct}, plus an estimate for every concept linked from one of those. */
	public static Map<Long, Double> spread(Map<Long, Double> direct, ConceptGraph graph, ConceptFeatures features) {
		return spread(direct, links(direct, graph, features, Map.of()));
	}

	private static Map<Long, Double> spread(Map<Long, Double> direct, List<Link> links) {
		Map<Long, Double> shift = new HashMap<>();
		for (Link l : links) {
			if (!direct.containsKey(l.to)) {
				shift.merge(l.to, PASS_ON * l.closeness * (logit(direct.get(l.from)) - logit(PRIOR)), Double::sum);
			}
		}
		Map<Long, Double> out = new HashMap<>(direct);
		shift.forEach((id, s) -> out.put(id, sigmoid(logit(PRIOR) + Math.clamp(s, -MAX_SHIFT, MAX_SHIFT))));
		return out;
	}

	/**
	 * @param because the concept they know that leads here most directly
	 * @param byMeaning no reader's click or fact leads from {@code because} to here, only a similar summary
	 * @param score how well it follows from what they know, times how likely it is to be new
	 */
	public record Next(long conceptId, long because, boolean byMeaning, double pKnown, double score) {
	}

	/**
	 * Concepts they probably don't know, next to ones they do, best first. Nearly the same subject
	 * (Antarctica, Antarctic) is no step forward, so a middling distance is best. Ones they said are new
	 * to them qualify; ones they have already come across here don't. Each further pick that follows from the same
	 * concept counts for less, so one favourite doesn't fill the list.
	 *
	 * @param similar for some of those they know, concepts close in meaning, whether or not the graph links them
	 * @param ranked whether each list in {@code similar} has the ones readers likely go on to first; if not, only
	 *        how close they are counts
	 */
	public static List<Next> frontier(Map<Long, Double> direct, ConceptGraph graph, ConceptFeatures features,
			Map<Long, List<Long>> similar, boolean ranked, int limit) {
		List<Link> links = links(direct, graph, features, similar);
		Map<Long, Double> estimates = spread(direct, links);
		Map<Long, Double> unsupported = new HashMap<>(); // product of (1 - support) over the known neighbours
		Map<Long, Link> strongest = new HashMap<>();
		Map<Long, Double> strongestSupport = new HashMap<>();
		for (Link l : links) {
			double support = 4 * l.closeness * (1 - l.closeness) * beyondPrior(direct.get(l.from));
			if (l.byMeaning) {
				// Nothing links them, and at a distance many only share a word.
				// The ranker orders one topic's list, so the first of a poor list is no better than its closeness.
				support *= l.closeness * (ranked ? l.likely : 1);
			}
			if (support <= 0 || direct.getOrDefault(l.to, 0.0) >= PRIOR) {
				continue;
			}
			unsupported.merge(l.to, 1 - support, (a, b) -> a * b);
			if (support > strongestSupport.getOrDefault(l.to, 0.0)) {
				strongestSupport.put(l.to, support);
				strongest.put(l.to, l);
			}
		}
		List<Next> left = new ArrayList<>();
		unsupported.forEach((id, u) -> {
			double p = estimates.get(id);
			left.add(new Next(id, strongest.get(id).from, strongest.get(id).byMeaning, p, (1 - u) * (1 - p)));
		});
		List<Next> out = new ArrayList<>();
		// Counted apart for each kind: otherwise the linked ones, which score higher, leave the similar ones only
		// the concepts that lead nowhere much.
		Map<Boolean, Map<Long, Integer>> used = Map.of(true, new HashMap<>(), false, new HashMap<>());
		Comparator<Next> best = Comparator
			.comparingDouble((Next n) -> n.score * Math.pow(0.6, used.get(n.byMeaning).getOrDefault(n.because, 0)))
			.thenComparing(Comparator.comparingLong(Next::conceptId).reversed()); // ties: always the same order
		while (out.size() < limit && !left.isEmpty()) {
			Next next = left.stream().max(best).get();
			left.remove(next);
			out.add(next);
			used.get(next.byMeaning).merge(next.because, 1, Integer::sum);
		}
		return out;
	}

	/** 0 for a concept we know nothing about or that is probably new, up to 1 for one they surely know. */
	public static double beyondPrior(double p) {
		return Math.max(0, (p - PRIOR) / (1 - PRIOR));
	}

	/** @param likely from 1 for the first in its list of similar ones, towards 0 for the last */
	private record Link(long from, long to, double closeness, boolean byMeaning, double likely) {
	}

	private static List<Link> links(Map<Long, Double> direct, ConceptGraph graph, ConceptFeatures features,
			Map<Long, List<Long>> similar) {
		Map<Long, Map<Long, Integer>> targets = new HashMap<>(); // from -> to -> place among the similar, or -1 if linked
		Set<Long> ids = new HashSet<>(direct.keySet());
		for (long id : direct.keySet()) {
			Map<Long, Integer> out = new LinkedHashMap<>();
			graph.neighbors(id, NEIGHBORS).forEach(e -> out.put(e.dst(), -1));
			var near = similar.getOrDefault(id, List.of());
			for (int i = 0; i < near.size(); i++) {
				out.putIfAbsent(near.get(i), i);
			}
			targets.put(id, out);
			ids.addAll(out.keySet());
		}
		var f = features.features(ids);
		List<Link> links = new ArrayList<>();
		targets.forEach((from, out) -> {
			var a = f.get(from);
			out.forEach((to, place) -> {
				var b = f.get(to);
				if (to.equals(from) || a == null || b == null || a.vector() == null || b.vector() == null) {
					return;
				}
				double closeness = Math.clamp((dot(a.vector(), b.vector()) - UNRELATED) / (SAME - UNRELATED), 0, 1);
				if (closeness > 0) {
					links.add(new Link(from, to, closeness, place >= 0,
							place < 0 ? 1 : 1 - place / (double) similar.get(from).size()));
				}
			});
		});
		return links;
	}

	private static double dot(float[] a, float[] b) {
		double s = 0;
		for (int i = 0; i < a.length; i++) {
			s += a[i] * b[i];
		}
		return s;
	}

	private static double logit(double p) {
		return Math.log(p / (1 - p));
	}

	private static double sigmoid(double x) {
		return 1 / (1 + Math.exp(-x));
	}
}
