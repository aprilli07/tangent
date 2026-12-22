package dev.tangent.api.onboarding;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.HashSet;
import java.util.List;
import java.util.Random;
import java.util.Set;
import java.util.stream.Collectors;

import dev.tangent.api.onboarding.OnboardingTopics.Interest;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class OnboardingTopicsTest {

	private final List<Interest> all;

	OnboardingTopicsTest() throws Exception {
		all = new OnboardingTopics(JsonMapper.builder().build()).all();
	}

	private static Set<String> titles(List<Interest> interests) {
		return interests.stream().flatMap(i -> i.topics().stream()).flatMap(List::stream).collect(Collectors.toSet());
	}

	@Test
	void theFileHasThreeFullLevelsPerInterestAndNoTitleTwice() {
		assertThat(all).extracting(Interest::slug).doesNotHaveDuplicates().allMatch(s -> s.matches("[a-z]+"));
		assertThat(all).allSatisfy(i -> assertThat(i.topics()).hasSize(3).allSatisfy(l -> assertThat(l).hasSize(5)));
		assertThat(titles(all)).hasSize(all.size() * 15);
	}

	@Test
	void cardsAreSpreadOverInterestsAndLevels() {
		var chosen = all.subList(0, 3);
		for (int seed = 0; seed < 50; seed++) {
			var cards = OnboardingTopics.pick(chosen, titles(all), 15, new Random(seed));

			assertThat(cards).hasSize(15).doesNotHaveDuplicates();
			for (Interest i : chosen) {
				assertThat(cards.stream().filter(titles(List.of(i))::contains).count()).isEqualTo(5);
			}
			for (int level = 0; level < 3; level++) {
				var titles = new HashSet<String>();
				for (Interest i : chosen) {
					titles.addAll(i.topics().get(level));
				}
				assertThat(cards.stream().filter(titles::contains).count()).isEqualTo(5);
				assertThat(titles).contains(cards.get(level)); // famous first, then harder
			}
		}
	}

	@Test
	void oneInterestOrAllOfThemStillFillTheDeck() {
		assertThat(OnboardingTopics.pick(all.subList(0, 1), titles(all), 15, new Random(1))).hasSize(15);
		assertThat(OnboardingTopics.pick(all, titles(all), 15, new Random(1))).hasSize(15);
	}

	@Test
	void titlesWithoutACardArePassedOver() {
		var available = titles(all);
		available.removeAll(all.getFirst().topics().getFirst());
		var cards = OnboardingTopics.pick(all.subList(0, 1), available, 15, new Random(1));
		assertThat(cards).hasSize(10).allMatch(available::contains);
	}
}
