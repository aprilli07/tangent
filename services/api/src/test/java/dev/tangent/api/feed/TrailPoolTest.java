package dev.tangent.api.feed;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.stream.LongStream;

import org.junit.jupiter.api.Test;

class TrailPoolTest {

	private static TrailPool.Entry entry(String interest, long... path) {
		return new TrailPool.Entry(interest, LongStream.of(path).boxed().toList(), null, Map.of());
	}

	@Test
	void interestsTakeTurnsAndTheDayDecidesTheOrder() {
		var pool = Map.of("a", List.of(entry("a", 1), entry("a", 2), entry("a", 3)), "b", List.of(entry("b", 4)), "c",
				List.of(entry("c", 5), entry("c", 6)));
		var monday = TrailPool.arrange(pool, new Random(1));

		assertThat(monday).hasSize(6);
		assertThat(monday.subList(0, 3)).extracting(TrailPool.Entry::interest).containsExactlyInAnyOrder("a", "b", "c");
		assertThat(TrailPool.arrange(pool, new Random(1))).isEqualTo(monday);
		assertThat(LongStream.range(2, 12).mapToObj(day -> TrailPool.arrange(pool, new Random(day))).distinct().count())
			.isGreaterThan(1);
	}

	@Test
	void theRankerDecidesTheOrderAndWithoutItFrontierAndInterestsTakeTurns() {
		var f1 = entry(null, 1);
		var f2 = entry(null, 2);
		var liked = entry("a", 3);
		var other = entry("b", 4);
		assertThat(FeedService.byScore(List.of(f1, f2, liked, other), List.of(0.1, -2.0, 3.0, 0.5)))
			.containsExactly(liked, other, f1, f2);
		assertThat(FeedService.byHand(List.of(f1, f2), List.of(other, liked), Set.of("a"))).containsExactly(f1, liked, f2, other);
	}

	@Test
	void trailsThatMostlyRepeatOthersAreLeftOut() {
		var first = entry("a", 1, 2, 3);
		var oneInCommon = entry("a", 4, 3, 5);
		var twoInCommon = entry("a", 6, 2, 3);
		var startsOnAStep = entry("a", 5, 8, 9);
		assertThat(TrailPool.spread(List.of(first, oneInCommon, twoInCommon, startsOnAStep), 10))
			.containsExactly(first, oneInCommon);
		assertThat(TrailPool.spread(List.of(first, oneInCommon), 1)).containsExactly(first);
		assertThat(TrailPool.isNew(List.of(1L, 2L), Set.of())).isTrue();
	}
}
