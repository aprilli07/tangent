package dev.tangent.api.feed;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;

import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.UUID;
import java.util.stream.LongStream;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;

class ExperimentTest {

	private static final Experiment FIRST = new Experiment(1, "first", false, null);
	private static final Experiment SECOND = new Experiment(2, "second", false, null);

	private static List<TrailPool.Entry> order(long... topics) {
		return LongStream.of(topics).mapToObj(t -> new TrailPool.Entry("i", List.of(t), null, Map.of())).toList();
	}

	@Test
	void groupsAreSteadyEvenAndDifferentInEachTest() {
		var random = new Random(37);
		var users = Stream.generate(() -> new UUID(random.nextLong(), random.nextLong())).limit(20_000).toList();
		assertThat(users).allMatch(u -> FIRST.arm(u).equals(new Experiment(9, "first", false, 5L).arm(u)));
		assertThat(users.stream().filter(u -> FIRST.arm(u).equals("b")).count() / 20_000.0).isCloseTo(0.5, within(0.015));
		assertThat(users.stream().filter(u -> FIRST.arm(u).equals(SECOND.arm(u))).count() / 20_000.0).isCloseTo(0.5, within(0.015));
		// Fixed: another way of dividing would move people to the other group in the middle of a test.
		assertThat(Stream.of(1, 2, 3, 4, 5, 6).map(i -> FIRST.arm(new UUID(0, i))).toList()).isEqualTo(FIXED);
	}

	private static final List<String> FIXED = List.of("b", "a", "a", "b", "a", "a");

	@Test
	void bothOrdersGetEquallyGoodPlaces() {
		var a = order(1, 2, 3, 4, 5, 6, 7, 8, 9, 10);
		var b = order(11, 12, 13, 14, 15, 16, 17, 18, 19, 20);
		int[] first = new int[10];
		var random = new Random(37);
		for (int run = 0; run < 10_000; run++) {
			var mixed = Experiment.interleave(a, b, 10, random);
			assertThat(mixed).hasSize(10);
			assertThat(mixed.stream().filter(p -> p.by().equals("a")).map(Experiment.Pick::entry)).isEqualTo(a.subList(0, 5));
			for (int i = 0; i < 10; i++) {
				first[i] += mixed.get(i).by().equals("a") ? 1 : 0;
			}
		}
		assertThat(first).satisfies(counts -> {
			for (int n : counts) {
				assertThat(n / 10_000.0).isCloseTo(0.5, within(0.02));
			}
		});
	}

	@Test
	void aTrailIsShownOnceAndPicksWithoutAnAnswerGetNoCredit() {
		var mixed = Experiment.interleave(order(1, 2, 3), order(1), 10, new Random(1));
		assertThat(mixed).extracting(p -> p.entry().path().getFirst()).containsExactly(1L, 2L, 3L);
		// If b picks 1 first, a answers with 2. If a does, b has nothing left.
		assertThat(mixed.getLast().by()).isNull();
		assertThat(mixed.stream().filter(p -> "a".equals(p.by())).count()).isEqualTo(mixed.stream().filter(p -> "b".equals(p.by())).count());
		assertThat(Experiment.interleave(List.of(), List.of(), 10, new Random(1))).isEmpty();
	}
}
