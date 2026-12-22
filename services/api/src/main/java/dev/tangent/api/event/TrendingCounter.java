package dev.tangent.api.event;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.LongStream;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.data.redis.core.script.RedisScript;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Counts interest in each concept per hour, in Redis. A person counts once per concept, action and
 * hour: that stops one keen reader from making a trend, and makes a replay add nothing.
 */
@Component
public class TrendingCounter {

	/** What each action says about interest. Trails choose the cards, so merely seeing one says little. */
	private static final Map<String, Integer> WEIGHTS = Map.of("card_view", 1, "branch", 2, "go_deeper", 3, "save", 3);

	public static final int MAX_HOURS = 7 * 24;

	/** Hours stay a day longer than anyone can ask for. */
	private static final Duration KEEP = Duration.ofHours(MAX_HOURS + 24);

	/** Remember who did what and add the weight in one step, so a crash between the two can't miscount. */
	private static final RedisScript<Long> COUNT = new DefaultRedisScript<>("""
			local added = redis.call('SADD', KEYS[1], ARGV[1])
			if added == 1 then redis.call('ZINCRBY', KEYS[2], ARGV[2], ARGV[3]) end
			redis.call('EXPIREAT', KEYS[1], ARGV[4])
			redis.call('EXPIREAT', KEYS[2], ARGV[4])
			return added
			""", Long.class);

	public record Trend(long conceptId, double score) {
	}

	private final StringRedisTemplate redis;
	private final ObjectMapper json;
	private final Clock clock = Clock.systemUTC();

	public TrendingCounter(StringRedisTemplate redis, ObjectMapper json) {
		this.redis = redis;
		this.json = json;
	}

	@Component
	@ConditionalOnProperty(name = "tangent.loaders.events.enabled", havingValue = "true", matchIfMissing = true)
	static class Listener {

		private final TrendingCounter counter;

		Listener(TrendingCounter counter) {
			this.counter = counter;
		}

		@KafkaListener(id = "trending-counter", topics = "${tangent.topics.user-events}", groupId = "tangent-trending")
		void onMessage(ConsumerRecord<String, String> record) {
			counter.count(counter.json.readValue(record.value(), InteractionEvent.class).checked());
		}
	}

	/** @return whether it added anything: not for repeats, other actions, or events outside the window */
	boolean count(InteractionEvent e) {
		Integer weight = WEIGHTS.get(e.type());
		Instant now = clock.instant();
		if (weight == null || e.conceptId() == null || e.occurredAt().isBefore(now.minus(KEEP))
				|| e.occurredAt().isAfter(now.plus(1, ChronoUnit.HOURS))) {
			return false;
		}
		UUID person = e.userId() == null ? e.eventId() : e.userId();
		long hour = hour(e.occurredAt());
		Long added = redis.execute(COUNT, List.of("trending:seen:" + hour, "trending:" + hour),
				e.conceptId() + ":" + e.type() + ":" + person, weight.toString(), e.conceptId().toString(),
				Long.toString(hour * 3600 + KEEP.toSeconds()));
		return added != null && added == 1;
	}

	/** The concepts with most interest in the last {@code hours} hours, counting the current one. */
	public List<Trend> top(int hours, int limit) {
		long current = hour(clock.instant());
		var keys = LongStream.rangeClosed(current - hours + 1, current).mapToObj(h -> "trending:" + h).toList();
		var scores = redis.opsForZSet().unionWithScores(keys.getFirst(), keys.subList(1, keys.size()));
		return scores == null ? List.of()
				: scores.stream()
					.map(t -> new Trend(Long.parseLong(t.getValue()), t.getScore()))
					.sorted(Comparator.comparingDouble(Trend::score).reversed().thenComparing(Trend::conceptId))
					.limit(limit)
					.toList();
	}

	private static long hour(Instant at) {
		return at.getEpochSecond() / 3600;
	}
}
