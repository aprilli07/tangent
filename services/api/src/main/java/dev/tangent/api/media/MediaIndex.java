package dev.tangent.api.media;

import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;

import dev.tangent.api.config.TangentProperties;
import dev.tangent.api.trail.MediaKinds;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * The kinds of media attached to each concept (~25K concepts, under a megabyte), so the trail search
 * can favour steps that add a kind without a query per candidate. Reloaded when older than
 * {@link #MAX_AGE}, since the linker keeps adding links.
 */
@Component
public class MediaIndex implements MediaKinds {

	static final Duration MAX_AGE = Duration.ofMinutes(10);

	private final JdbcTemplate jdbc;
	private final double minConfidence;
	private volatile Map<Long, Integer> kinds = Map.of();
	private volatile Instant loadedAt = Instant.EPOCH;

	public MediaIndex(JdbcTemplate jdbc, TangentProperties props) {
		this.jdbc = jdbc;
		this.minConfidence = props.trails().media().minConfidence();
	}

	@Override
	public int kinds(long conceptId) {
		return kinds.getOrDefault(conceptId, 0);
	}

	/** Call before a search: reloads if stale, so lookups during the search stay cheap. */
	public MediaIndex fresh() {
		if (Duration.between(loadedAt, Instant.now()).compareTo(MAX_AGE) > 0) {
			reload();
		}
		return this;
	}

	private synchronized void reload() {
		if (Duration.between(loadedAt, Instant.now()).compareTo(MAX_AGE) <= 0) {
			return;
		}
		Map<Long, Integer> next = new HashMap<>();
		jdbc.query("""
				SELECT DISTINCT cc.concept_id, ci.kind
				FROM content_concepts cc JOIN content_items ci ON ci.id = cc.content_id
				WHERE ci.source <> 'wikipedia' AND cc.confidence >= ?
				  AND (ci.source <> 'youtube' OR ci.refreshed_at > now() - interval '30 days')
				""", rs -> {
			int bit = MediaPicker.KINDS.indexOf(rs.getString("kind"));
			if (bit >= 0) {
				next.merge(rs.getLong("concept_id"), 1 << bit, (a, b) -> a | b);
			}
		}, minConfidence);
		kinds = next;
		loadedAt = Instant.now();
	}
}
