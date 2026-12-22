package dev.tangent.api.feed;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.UUID;
import java.util.random.RandomGenerator;

/**
 * A running test of the start screen's order: hand-written (a) against a ranker's (b). Started, stopped
 * and read with `make experiment…`; see services/ml/tangent_ml/experiment.
 *
 * @param interleaved everyone gets both orders in one list, instead of one of them each
 * @param rankerId null if b is the hand-written order too
 */
record Experiment(long id, String name, boolean interleaved, Long rankerId) {

	/** The same group every time; the name is part of it, so each test divides people differently. */
	String arm(UUID user) {
		try {
			byte[] hash = MessageDigest.getInstance("SHA-256").digest((name + ":" + user).getBytes(StandardCharsets.UTF_8));
			return (hash[0] & 1) == 0 ? "a" : "b";
		}
		catch (NoSuchAlgorithmException e) {
			throw new IllegalStateException(e);
		}
	}

	/** @param by the order that picked it, a or b; null if the other had nothing left to answer with */
	record Pick(TrailPool.Entry entry, String by) {
	}

	/**
	 * Team-draft interleaving: in every round each order adds its best trail that isn't shown yet, and
	 * chance decides which goes first. So both get equally good places, and what people open tells which
	 * order they prefer.
	 */
	static List<Pick> interleave(List<TrailPool.Entry> a, List<TrailPool.Entry> b, int count, RandomGenerator random) {
		List<Pick> out = new ArrayList<>();
		var shown = new HashSet<Long>();
		while (out.size() < count) {
			boolean aFirst = random.nextBoolean();
			var first = next(aFirst ? a : b, shown);
			if (first != null) {
				shown.addAll(first.path());
			}
			var second = next(aFirst ? b : a, shown);
			if (second != null) {
				shown.addAll(second.path());
			}
			if (first == null && second == null) {
				break;
			}
			boolean fair = first != null && second != null;
			if (first != null) {
				out.add(new Pick(first, !fair ? null : aFirst ? "a" : "b"));
			}
			if (second != null && out.size() < count) {
				out.add(new Pick(second, !fair ? null : aFirst ? "b" : "a"));
			}
		}
		return out;
	}

	private static TrailPool.Entry next(List<TrailPool.Entry> order, HashSet<Long> shown) {
		return order.stream().filter(e -> TrailPool.isNew(e.path(), shown)).findFirst().orElse(null);
	}
}
