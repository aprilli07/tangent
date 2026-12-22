package dev.tangent.api.onboarding;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Random;
import java.util.Set;

import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

/**
 * The interests a new person picks from, and topics that show how much they know about each: famous
 * ones, ones some people know, and ones few do. Chosen by hand in onboarding.json, because Wikipedia's
 * most-read pages are mostly actors and films.
 */
@Component
public class OnboardingTopics {

	/** @param topics Wikipedia titles in three lists, best known first */
	public record Interest(String slug, String name, String emoji, List<List<String>> topics) {
	}

	private final List<Interest> interests;

	public OnboardingTopics(ObjectMapper json) throws IOException {
		try (InputStream in = new ClassPathResource("onboarding.json").getInputStream()) {
			this.interests = List.copyOf(json.readValue(in, new TypeReference<List<Interest>>() {
			}));
		}
	}

	public List<Interest> all() {
		return interests;
	}

	public boolean known(String slug) {
		return interests.stream().anyMatch(i -> i.slug().equals(slug));
	}

	/**
	 * Up to {@code count} different titles from these interests, spread evenly over the interests and
	 * over how well known the topics are, and shown in turn: famous, less so, obscure, famous again.
	 *
	 * @param available titles that have a card; others are passed over
	 */
	static List<String> pick(List<Interest> chosen, Set<String> available, int count, Random random) {
		var order = new ArrayList<>(chosen);
		Collections.shuffle(order, random);
		List<List<String>> levels = new ArrayList<>();
		int turn = 0;
		for (int level = 0; level < 3; level++) {
			List<List<String>> decks = new ArrayList<>();
			for (Interest i : order) {
				var deck = new ArrayList<>(i.topics().get(level));
				deck.retainAll(available);
				Collections.shuffle(deck, random);
				decks.add(deck);
			}
			// Each level starts where an even share of the last one ended, so no interest always goes first.
			levels.add(deal(decks, turn));
			turn += Math.ceilDiv(count, 3);
		}
		var picked = new LinkedHashSet<String>();
		int longest = levels.stream().mapToInt(Collection::size).max().orElse(0);
		for (int i = 0; i < longest; i++) {
			for (List<String> level : levels) {
				if (i < level.size() && picked.size() < count) {
					picked.add(level.get(i));
				}
			}
		}
		return List.copyOf(picked);
	}

	/** One title from each deck in turn, from deck {@code start}, until all are empty. */
	private static List<String> deal(List<List<String>> decks, int start) {
		List<String> out = new ArrayList<>();
		int longest = decks.stream().mapToInt(List::size).max().orElse(0);
		for (int i = 0; i < longest; i++) {
			for (int d = 0; d < decks.size(); d++) {
				var deck = decks.get((start + d) % decks.size());
				if (i < deck.size()) {
					out.add(deck.get(i));
				}
			}
		}
		return out;
	}
}
