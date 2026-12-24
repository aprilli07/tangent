package dev.tangent.api.feed;

import java.time.Duration;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;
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
 * about them, their interests, the ranker, the experiment or the day changed.
 */
@Service
public class FeedService {

	private static final String EMPTY = "{\"id\":null,\"personal\":false,\"trails\":[]}";
	private static final Duration KEEP = Duration.ofDays(7);

	/** How many trails each way of choosing may fill; the rest comes from today's selection. */
	private static final int FROM_FRONTIER = 5;
	/**
	 * Of those, topics no link leads to, only a similar summary. They score lower than linked ones, so without
	 * places of their own nobody would see them, and nobody could tell whether people like them.
	 */
	private static final int BY_MEANING = 2;
	/** Enough suggestions to find both kinds in, and some whose trails repeat others. */
	private static final int LOOKED_AT = 100;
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

	public void forget(UUID user) {
		redis.delete(key(user));
	}

	private static String key(UUID user) {
		return "feed:user:" + user;
	}

	public String personal(UUID user) {
		String key = key(user);
		var values = redis.opsForValue().multiGet(List.of(key, TrailPool.DAY));
		var ranker = this.ranker.active();
		var experiment = lists.running();
		String version = values.get(1) + " " + ranker.orElse(0L) + " " + experiment.map(Experiment::id).orElse(0L) + " " + onboarding.interestsOf(user) + " " + stored.version(user);
		String cached = values.get(0);
		if (cached != null && cached.startsWith(version + "\n")) {
			return cached.substring(version.length() + 1);
		}
		String feed = json.writeValueAsString(make(user, ranker.orElse(null), experiment.orElse(null)));
		redis.opsForValue().set(key, version + "\n" + feed, KEEP);
		return feed;
	}

	private Feed make(UUID user, Long active, Experiment experiment) {
		var familiar = knowledge.familiarity(user);
		var direct = stored.direct(user);
		var interests = Set.copyOf(onboarding.interestsOf(user));

		var suggestions = knowledge.frontier(user, LOOKED_AT);
		var shown = new HashSet<Long>();
		var sources = new HashSet<String>(); // one per topic they know: several around the same one are much alike
		var similar = trails(suggestions.stream().filter(s -> s.byMeaning() && sources.add(s.because())).toList(), BY_MEANING,
				familiar, shown);
		var linked = trails(suggestions.stream().filter(s -> !s.byMeaning()).toList(), FROM_FRONTIER - similar.size(), familiar, shown);
		var frontier = inTurn(linked, similar);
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

		// During an experiment, that decides who gets the ranker; otherwise everyone does, if one is active.
		String arm = experiment == null || experiment.interleaved() ? null : experiment.arm(user);
		Long asked = experiment == null ? active : "a".equals(arm) ? null : experiment.rankerId();
		var scores = asked == null || all.isEmpty() ? Optional.<List<Double>>empty()
				: ranker.scores(asked, all.stream().map(features::get).toList());
		var ranked = scores.map(s -> TrailPool.spread(byScore(all, s), TrailPool.FEED_SIZE));

		List<Experiment.Pick> picks;
		if (experiment != null && experiment.interleaved() && (asked == null || ranked.isPresent())) {
			var byHand = byHand(frontier, others, interests);
			picks = Experiment.interleave(byHand, ranked.orElse(byHand), TrailPool.FEED_SIZE, ThreadLocalRandom.current());
		}
		else {
			picks = ranked.orElseGet(() -> byHand(frontier, others, interests))
				.stream()
				.map(e -> new Experiment.Pick(e, null))
				.toList();
		}
		var chosen = picks.stream().map(Experiment.Pick::entry).toList();

		var items = picks.stream()
			.map(p -> new FeedLists.Item(p.entry().card().trailId(), features.get(p.entry()), p.by()))
			.toList();
		UUID id = items.isEmpty() ? null
				: lists.save(user, scores.isPresent() ? asked : null, experiment == null ? null : experiment.id(), arm, items);
		boolean personal = chosen.stream().anyMatch(e -> e.interest() == null || interests.contains(e.interest()));
		return new Feed(id, personal, chosen.stream().map(TrailPool.Entry::card).toList());
	}

	/** Trails from the first {@code count} suggestions that lead somewhere new. Trying each costs a search, so not all are. */
	private List<TrailPool.Entry> trails(List<KnowledgeService.Suggestion> from, int count, Map<Long, Double> familiar, Set<Long> shown) {
		List<TrailPool.Entry> out = new ArrayList<>();
		for (var s : from.subList(0, Math.min(from.size(), 3 * count))) {
			if (out.size() == count) {
				break;
			}
			if (shown.contains(s.concept().id())) {
				continue;
			}
			String reason = s.byMeaning() ? "Similar to " + s.because()
					: (s.becausePKnown() >= 0.5 ? "Because you know " : "Because you read about ") + s.because();
			pool.card(s.concept(), reason, familiar).filter(m -> TrailPool.isNew(m.path(), shown)).ifPresent(m -> {
				var features = new HashMap<>(m.features());
				features.put("by_meaning", s.byMeaning() ? 1.0 : 0.0);
				out.add(new TrailPool.Entry(null, m.path(), m.card(), features));
				shown.addAll(m.path());
			});
		}
		return out;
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
		var out = inTurn(frontier, fromInterests);
		out.addAll(take(others, TrailPool.FEED_SIZE - out.size(), shown));
		return out;
	}

	private static List<TrailPool.Entry> inTurn(List<TrailPool.Entry> a, List<TrailPool.Entry> b) {
		List<TrailPool.Entry> out = new ArrayList<>();
		for (int i = 0; i < Math.max(a.size(), b.size()); i++) {
			if (i < a.size()) {
				out.add(a.get(i));
			}
			if (i < b.size()) {
				out.add(b.get(i));
			}
		}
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
