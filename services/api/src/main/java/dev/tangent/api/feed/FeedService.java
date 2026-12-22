package dev.tangent.api.feed;

import java.time.Duration;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.stream.IntStream;

import dev.tangent.api.knowledge.KnowledgeModel;
import dev.tangent.api.knowledge.KnowledgeRepository;
import dev.tangent.api.knowledge.KnowledgeService;
import dev.tangent.api.onboarding.OnboardingRepository;
import dev.tangent.api.trail.TrailBuilder;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import tools.jackson.databind.ObjectMapper;

/**
 * The start screen's trails, as JSON from Redis. Signed out: today's selection from the
 * {@link TrailPool}. Signed in: made for them, and made again on the first request after what we know
 * about them, their interests, the ranker or the day changed.
 */
@Service
public class FeedService {

	private static final String EMPTY = "{\"id\":null,\"personal\":false,\"trails\":[]}";
	private static final Duration KEEP = Duration.ofDays(7);

	/** How many trails each way of choosing may fill; the rest comes from today's selection. */
	private static final int FROM_FRONTIER = 5;
	private static final int FROM_INTERESTS = 5;

	/** A pool trail isn't for someone to whom its steps are, on average, more familiar than this. */
	private static final double TOO_FAMILIAR = 0.25;

	private final TrailPool pool;
	private final TrailBuilder builder;
	private final RankerClient ranker;
	private final FeedLists lists;
	private final KnowledgeService knowledge;
	private final KnowledgeRepository stored;
	private final OnboardingRepository onboarding;
	private final StringRedisTemplate redis;
	private final ObjectMapper json;

	FeedService(TrailPool pool, TrailBuilder builder, RankerClient ranker, FeedLists lists, KnowledgeService knowledge,
			KnowledgeRepository stored, OnboardingRepository onboarding, StringRedisTemplate redis, ObjectMapper json) {
		this.pool = pool;
		this.builder = builder;
		this.ranker = ranker;
		this.lists = lists;
		this.knowledge = knowledge;
		this.stored = stored;
		this.onboarding = onboarding;
		this.redis = redis;
		this.json = json;
	}

	/** Empty until the first pool is made. */
	public String popular() {
		String feed = redis.opsForValue().get(TrailPool.POPULAR);
		return feed == null ? EMPTY : feed;
	}

	public String personal(UUID user) {
		String key = "feed:user:" + user;
		var values = redis.opsForValue().multiGet(List.of(key, TrailPool.DAY));
		var ranker = this.ranker.active();
		String version = values.get(1) + " " + ranker.orElse(0L) + " " + onboarding.interestsOf(user) + " " + stored.version(user);
		String cached = values.get(0);
		if (cached != null && cached.startsWith(version + "\n")) {
			return cached.substring(version.length() + 1);
		}
		String feed = json.writeValueAsString(make(user, ranker));
		redis.opsForValue().set(key, version + "\n" + feed, KEEP);
		return feed;
	}

	private Feed make(UUID user, Optional<Long> ranker) {
		var familiar = knowledge.familiarity(user);
		var direct = stored.direct(user);
		var interests = Set.copyOf(onboarding.interestsOf(user));

		List<TrailPool.Entry> frontier = new ArrayList<>();
		var shown = new HashSet<Long>();
		for (var s : knowledge.frontier(user, 3 * FROM_FRONTIER)) {
			if (frontier.size() == FROM_FRONTIER) {
				break;
			}
			if (shown.contains(s.concept().id())) {
				continue;
			}
			String reason = (s.becausePKnown() >= 0.5 ? "Because you know " : "Because you read about ") + s.because();
			pool.card(s.concept(), reason, familiar).filter(m -> TrailPool.isNew(m.path(), shown)).ifPresent(m -> {
				frontier.add(new TrailPool.Entry(null, m.path(), m.card(), m.features()));
				shown.addAll(m.path());
			});
		}
		List<TrailPool.Entry> others = pool.entries()
			.stream()
			.filter(e -> direct.getOrDefault(e.path().getFirst(), 0.0) < KnowledgeModel.PRIOR)
			.filter(e -> average(e.path(), familiar) <= TOO_FAMILIAR)
			.toList();

		List<TrailPool.Entry> all = new ArrayList<>(frontier);
		all.addAll(others);
		var ids = new HashSet<>(direct.keySet());
		all.forEach(e -> ids.add(e.path().getFirst()));
		var vectors = builder.features().features(ids);
		Map<TrailPool.Entry, Map<String, Double>> features = new IdentityHashMap<>();
		all.forEach(e -> features.put(e, TrailFeatures.forReader(e.features(), e.path(), direct, familiar,
				e.interest() != null && interests.contains(e.interest()), e.interest() == null, vectors)));

		var scores = ranker.flatMap(r -> all.isEmpty() ? Optional.empty()
				: this.ranker.scores(r, all.stream().map(features::get).toList()));
		var chosen = scores.map(s -> TrailPool.spread(byScore(all, s), TrailPool.FEED_SIZE))
			.orElseGet(() -> byHand(frontier, others, interests));

		var items = chosen.stream().map(e -> new FeedLists.Item(e.card().trailId(), features.get(e))).toList();
		UUID id = items.isEmpty() ? null : lists.save(user, scores.isPresent() ? ranker.get() : null, items);
		boolean personal = chosen.stream().anyMatch(e -> e.interest() == null || interests.contains(e.interest()));
		return new Feed(id, personal, chosen.stream().map(TrailPool.Entry::card).toList());
	}

	static List<TrailPool.Entry> byScore(List<TrailPool.Entry> entries, List<Double> scores) {
		return IntStream.range(0, entries.size())
			.boxed()
			.sorted(Comparator.comparingDouble((Integer i) -> scores.get(i)).reversed())
			.map(entries::get)
			.toList();
	}

	/** The order used until a ranker beats it: frontier and interests in turn, then today's selection. */
	static List<TrailPool.Entry> byHand(List<TrailPool.Entry> frontier, List<TrailPool.Entry> others, Set<String> interests) {
		var shown = new HashSet<Long>();
		frontier.forEach(e -> shown.addAll(e.path()));
		var fromInterests = take(others.stream().filter(e -> interests.contains(e.interest())).toList(), FROM_INTERESTS, shown);
		List<TrailPool.Entry> out = new ArrayList<>();
		for (int i = 0; i < Math.max(frontier.size(), fromInterests.size()); i++) {
			if (i < frontier.size()) {
				out.add(frontier.get(i));
			}
			if (i < fromInterests.size()) {
				out.add(fromInterests.get(i));
			}
		}
		out.addAll(take(others, TrailPool.FEED_SIZE - out.size(), shown));
		return out;
	}

	private static List<TrailPool.Entry> take(List<TrailPool.Entry> from, int count, Set<Long> shown) {
		List<TrailPool.Entry> out = new ArrayList<>();
		for (var e : from) {
			if (out.size() < count && TrailPool.isNew(e.path(), shown)) {
				out.add(e);
				shown.addAll(e.path());
			}
		}
		return out;
	}

	private static double average(List<Long> path, Map<Long, Double> familiar) {
		return path.stream().mapToDouble(id -> familiar.getOrDefault(id, 0.0)).average().orElse(0);
	}
}
