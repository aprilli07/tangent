package dev.tangent.api.feed;

import java.time.Duration;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Random;
import java.util.function.Function;
import java.util.stream.Collectors;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.onboarding.OnboardingTopics;
import dev.tangent.api.trail.TrailBuilder;
import dev.tangent.api.trail.TrailRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

/**
 * Trails made in advance, one from each hand-picked onboarding topic, kept in Redis. Not from
 * Wikipedia's most-read pages: those are mostly new films, politicians and adult sites.
 *
 * <p>No bridges are written here: that costs money per trail, and most of these are never opened.
 */
@Component
public class TrailPool {

	private static final Logger log = LoggerFactory.getLogger(TrailPool.class);

	// A new number makes a deployment build new trails at once, not the next morning: 2 is without adult topics.
	static final String POOL = "feed:2:pool";
	static final String POPULAR = "feed:2:popular";
	static final String DAY = "feed:2:day";

	static final int LENGTH = 6;
	static final int FEED_SIZE = 10;

	/** A new day starts at 3 in the morning, when the fewest people would see the feed change. */
	private static final Duration NEW_DAY = Duration.ofHours(3);

	/**
	 * @param interest slug of the interest its topic belongs to
	 * @param features what the ranker knows about it that is the same for every reader
	 */
	record Entry(String interest, List<Long> path, FeedCard card, Map<String, Double> features) {
	}

	private final OnboardingTopics topics;
	private final ConceptRepository concepts;
	private final TrailBuilder builder;
	private final TrailRepository trails;
	private final FeedLists lists;
	private final StringRedisTemplate redis;
	private final ObjectMapper json;

	public TrailPool(OnboardingTopics topics, ConceptRepository concepts, TrailBuilder builder, TrailRepository trails,
			FeedLists lists, StringRedisTemplate redis, ObjectMapper json) {
		this.topics = topics;
		this.concepts = concepts;
		this.builder = builder;
		this.trails = trails;
		this.lists = lists;
		this.redis = redis;
		this.json = json;
	}

	static LocalDate today() {
		return LocalDateTime.now().minus(NEW_DAY).toLocalDate();
	}

	boolean isCurrent() {
		return today().toString().equals(redis.opsForValue().get(DAY));
	}

	/** Makes the pool and today's selection. The old ones are served until the new ones are ready. */
	synchronized int rebuild() {
		long start = System.nanoTime();
		LocalDate day = today();
		Map<String, List<Entry>> byInterest = new HashMap<>();
		int skipped = 0;
		for (var interest : topics.all()) {
			var titles = interest.topics().stream().flatMap(List::stream).toList();
			List<Entry> entries = new ArrayList<>();
			for (Concept seed : concepts.findByTitles(titles)) {
				var card = card(seed, interest.name(), Map.of());
				card.ifPresent(m -> entries.add(new Entry(interest.slug(), m.path(), m.card(), m.features())));
				skipped += card.isEmpty() ? 1 : 0;
			}
			byInterest.put(interest.slug(), entries);
		}
		List<Entry> pool = arrange(byInterest, new Random(day.toEpochDay()));
		if (pool.isEmpty()) {
			log.warn("No trails for the feed: are the onboarding topics loaded?");
			return 0;
		}
		var popular = spread(pool, FEED_SIZE);
		var items = popular.stream()
			.map(e -> new FeedLists.Item(e.card().trailId(),
					TrailFeatures.forReader(e.features(), e.path(), Map.of(), Map.of(), false, false, Map.of()), null))
			.toList();
		var feed = new Feed(lists.save(null, null, null, null, items), false, popular.stream().map(Entry::card).toList());
		redis.opsForValue().multiSet(Map.of(POOL, json.writeValueAsString(pool), POPULAR,
				json.writeValueAsString(feed), DAY, day.toString()));
		log.info("Trail pool: {} trails, {} topics led nowhere, {} ms", pool.size(), skipped,
				(System.nanoTime() - start) / 1_000_000);
		return pool.size();
	}

	record Made(List<Long> path, FeedCard card, Map<String, Double> features) {
	}

	/** A trail from this seed, saved so it can be opened; empty if the seed leads nowhere. */
	Optional<Made> card(Concept seed, String reason, Map<Long, Double> familiar) {
		return builder.build(seed.id(), LENGTH, familiar).map(built -> {
			var steps = concepts.findAllById(built.path());
			String picture = steps.stream().map(Concept::thumbnailUrl).filter(u -> u != null).findFirst().orElse(null);
			return new Made(built.path(), new FeedCard(trails.saveOnce(seed.title(), built.score(), built.path()), seed.title(),
					reason, steps.stream().skip(1).map(Concept::title).toList(), picture),
					TrailFeatures.ofTrail(built, steps, builder.features()));
		});
	}

	List<Entry> entries() {
		String stored = redis.opsForValue().get(POOL);
		return stored == null ? List.of() : json.readValue(stored, new TypeReference<List<Entry>>() {
		});
	}

	/** Shuffled for the day, then one from each interest in turn. */
	static List<Entry> arrange(Map<String, List<Entry>> byInterest, Random random) {
		var slugs = new ArrayList<>(byInterest.keySet());
		Collections.sort(slugs); // so the day alone decides the order
		Collections.shuffle(slugs, random);
		Map<String, List<Entry>> decks = slugs.stream().collect(Collectors.toMap(Function.identity(), s -> {
			var deck = new ArrayList<>(byInterest.get(s));
			Collections.shuffle(deck, random);
			return deck;
		}, (a, b) -> a, java.util.LinkedHashMap::new));
		List<Entry> out = new ArrayList<>();
		int longest = decks.values().stream().mapToInt(List::size).max().orElse(0);
		for (int i = 0; i < longest; i++) {
			for (var deck : decks.values()) {
				if (i < deck.size()) {
					out.add(deck.get(i));
				}
			}
		}
		return out;
	}

	/** The first {@code count} that don't mostly repeat each other. */
	static List<Entry> spread(List<Entry> entries, int count) {
		List<Entry> out = new ArrayList<>();
		var shown = new LinkedHashSet<Long>();
		for (Entry e : entries) {
			if (out.size() < count && isNew(e.path(), shown)) {
				out.add(e);
				shown.addAll(e.path());
			}
		}
		return out;
	}

	/** Whether a trail adds something: its topic isn't shown yet, and at most one other step is. */
	static boolean isNew(List<Long> path, java.util.Set<Long> shown) {
		return !shown.contains(path.getFirst()) && path.stream().filter(shown::contains).count() <= 1;
	}
}
