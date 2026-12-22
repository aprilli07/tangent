package dev.tangent.api.feed;

import java.time.Duration;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import dev.tangent.api.knowledge.KnowledgeModel;
import dev.tangent.api.knowledge.KnowledgeRepository;
import dev.tangent.api.knowledge.KnowledgeService;
import dev.tangent.api.onboarding.OnboardingRepository;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import tools.jackson.databind.ObjectMapper;

/**
 * The start screen's trails, as JSON from Redis. Signed out: today's selection from the
 * {@link TrailPool}. Signed in: made for them, and made again on the first request after what we know
 * about them, their interests or the day changed.
 */
@Service
public class FeedService {

	private static final String EMPTY = "{\"personal\":false,\"trails\":[]}";
	private static final Duration KEEP = Duration.ofDays(7);

	/** How many trails each way of choosing may fill; the rest comes from today's selection. */
	private static final int FROM_FRONTIER = 5;
	private static final int FROM_INTERESTS = 5;

	/** A pool trail isn't for someone to whom its steps are, on average, more familiar than this. */
	private static final double TOO_FAMILIAR = 0.25;

	private final TrailPool pool;
	private final KnowledgeService knowledge;
	private final KnowledgeRepository stored;
	private final OnboardingRepository onboarding;
	private final StringRedisTemplate redis;
	private final ObjectMapper json;

	public FeedService(TrailPool pool, KnowledgeService knowledge, KnowledgeRepository stored,
			OnboardingRepository onboarding, StringRedisTemplate redis, ObjectMapper json) {
		this.pool = pool;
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
		String version = values.get(1) + " " + onboarding.interestsOf(user) + " " + stored.version(user);
		String cached = values.get(0);
		if (cached != null && cached.startsWith(version + "\n")) {
			return cached.substring(version.length() + 1);
		}
		String feed = json.writeValueAsString(make(user));
		redis.opsForValue().set(key, version + "\n" + feed, KEEP);
		return feed;
	}

	private Feed make(UUID user) {
		var familiar = knowledge.familiarity(user);
		var direct = stored.direct(user);
		var shown = new HashSet<Long>();

		List<FeedCard> fromFrontier = new ArrayList<>();
		for (var s : knowledge.frontier(user, 3 * FROM_FRONTIER)) {
			if (fromFrontier.size() == FROM_FRONTIER) {
				break;
			}
			if (shown.contains(s.concept().id())) {
				continue;
			}
			String reason = (s.becausePKnown() >= 0.5 ? "Because you know " : "Because you read about ") + s.because();
			pool.card(s.concept(), reason, familiar).filter(m -> TrailPool.isNew(m.path(), shown)).ifPresent(m -> {
				fromFrontier.add(m.card());
				shown.addAll(m.path());
			});
		}

		Set<String> interests = Set.copyOf(onboarding.interestsOf(user));
		List<TrailPool.Entry> candidates = pool.entries()
			.stream()
			.filter(e -> direct.getOrDefault(e.path().getFirst(), 0.0) < KnowledgeModel.PRIOR)
			.filter(e -> average(e.path(), familiar) <= TOO_FAMILIAR)
			.toList();
		List<FeedCard> fromInterests = take(candidates.stream().filter(e -> interests.contains(e.interest())).toList(),
				FROM_INTERESTS, shown);

		List<FeedCard> all = new ArrayList<>();
		for (int i = 0; i < Math.max(fromFrontier.size(), fromInterests.size()); i++) {
			if (i < fromFrontier.size()) {
				all.add(fromFrontier.get(i));
			}
			if (i < fromInterests.size()) {
				all.add(fromInterests.get(i));
			}
		}
		boolean personal = !all.isEmpty();
		all.addAll(take(candidates, TrailPool.FEED_SIZE - all.size(), shown));
		return new Feed(personal, all);
	}

	private static List<FeedCard> take(List<TrailPool.Entry> from, int count, Set<Long> shown) {
		List<FeedCard> out = new ArrayList<>();
		for (var e : from) {
			if (out.size() < count && TrailPool.isNew(e.path(), shown)) {
				out.add(e.card());
				shown.addAll(e.path());
			}
		}
		return out;
	}

	private static double average(List<Long> path, Map<Long, Double> familiar) {
		return path.stream().mapToDouble(id -> familiar.getOrDefault(id, 0.0)).average().orElse(0);
	}
}
