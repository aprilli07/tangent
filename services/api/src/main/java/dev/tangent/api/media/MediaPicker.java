package dev.tangent.api.media;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

/**
 * Picks at most one attached item per trail step: the most confident links overall, subject to the
 * trail mixing at least {@code minKinds} kinds of media when its steps allow it, and no item twice.
 *
 * <p>Exact over kinds: a dynamic program over (step, set of kinds used so far) keeps the best total
 * confidence for each set, so "≥ 2 kinds" costs as little confidence as possible.
 */
public final class MediaPicker {

	public static final List<String> KINDS = List.of("video", "paper", "object");

	private MediaPicker() {
	}

	/** One entry per step, null where the step has no item. */
	public record Picked(List<Attachment> media) {

		public int kinds() {
			return (int) media.stream().filter(a -> a != null).map(Attachment::kind).distinct().count();
		}

		public double confidence() {
			return media.stream().filter(a -> a != null).mapToDouble(Attachment::confidence).sum();
		}
	}

	public static Picked pick(List<Long> path, List<Attachment> candidates, int minKinds) {
		Map<Long, List<Attachment>> byConcept = candidates.stream()
			.filter(a -> KINDS.contains(a.kind()))
			.collect(Collectors.groupingBy(Attachment::conceptId));
		int n = path.size();
		int masks = 1 << KINDS.size();
		// best[i][m]: highest total confidence over steps < i using exactly the kinds in m
		double[][] best = new double[n + 1][masks];
		Attachment[][] choice = new Attachment[n + 1][masks];
		int[][] from = new int[n + 1][masks];
		for (double[] row : best) {
			Arrays.fill(row, Double.NEGATIVE_INFINITY);
		}
		best[0][0] = 0;
		for (int i = 0; i < n; i++) {
			List<Attachment> options = byConcept.getOrDefault(path.get(i), List.of());
			for (int m = 0; m < masks; m++) {
				if (best[i][m] == Double.NEGATIVE_INFINITY) {
					continue;
				}
				relax(best, choice, from, i, m, m, null, best[i][m]);
				for (Attachment a : options) {
					int next = m | (1 << KINDS.indexOf(a.kind()));
					relax(best, choice, from, i, m, next, a, best[i][m] + a.confidence());
				}
			}
		}
		int end = 0;
		for (int m = 0; m < masks; m++) {
			if (best[n][m] == Double.NEGATIVE_INFINITY) {
				continue;
			}
			if (better(m, best[n][m], end, best[n][end], minKinds)) {
				end = m;
			}
		}
		Attachment[] media = new Attachment[n];
		for (int i = n, m = end; i > 0; i--) {
			media[i - 1] = choice[i][m];
			m = from[i][m];
		}
		return new Picked(dedupe(path, media, byConcept));
	}

	private static void relax(double[][] best, Attachment[][] choice, int[][] from, int i, int m, int next,
			Attachment a, double value) {
		if (value > best[i + 1][next]) {
			best[i + 1][next] = value;
			choice[i + 1][next] = a;
			from[i + 1][next] = m;
		}
	}

	/** Enough kinds beats too few; then more confidence; ties keep the earlier mask. */
	private static boolean better(int m, double value, int other, double otherValue, int minKinds) {
		boolean enough = Integer.bitCount(m) >= minKinds;
		boolean otherEnough = Integer.bitCount(other) >= minKinds;
		if (enough != otherEnough) {
			return enough;
		}
		if (!enough && Integer.bitCount(m) != Integer.bitCount(other)) {
			return Integer.bitCount(m) > Integer.bitCount(other);
		}
		return value > otherValue;
	}

	/**
	 * An item linked to two steps is shown once, on the step it's more about; the other step takes its
	 * next-best item of the same kind, so the kinds the program chose survive.
	 */
	private static List<Attachment> dedupe(List<Long> path, Attachment[] media,
			Map<Long, List<Attachment>> byConcept) {
		Integer[] order = new Integer[media.length];
		for (int i = 0; i < order.length; i++) {
			order[i] = i;
		}
		Arrays.sort(order, Comparator.comparingDouble(i -> media[i] == null ? 0 : -media[i].confidence()));
		Set<Long> used = new HashSet<>();
		List<Attachment> out = new ArrayList<>(Arrays.asList(media));
		for (int i : order) {
			Attachment a = media[i];
			if (a == null || used.add(a.contentId())) {
				continue;
			}
			Attachment swap = byConcept.getOrDefault(path.get(i), List.of()).stream()
				.filter(b -> b.kind().equals(a.kind()) && !used.contains(b.contentId()))
				.max(Comparator.comparingDouble(Attachment::confidence))
				.orElse(null);
			out.set(i, swap);
			if (swap != null) {
				used.add(swap.contentId());
			}
		}
		return out;
	}
}
