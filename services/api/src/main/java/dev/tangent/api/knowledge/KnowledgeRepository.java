package dev.tangent.api.knowledge;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Collection;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

/**
 * What each account knows: evidence per concept in user_concept_evidence, and the p_known that
 * {@link KnowledgeModel#direct} makes of it in user_concept_knowledge.
 */
@Repository
public class KnowledgeRepository {

	private final JdbcTemplate jdbc;

	public KnowledgeRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/**
	 * Notes that this happened, and works out p_known again. Only the last time of each kind is kept, so
	 * the result doesn't depend on the order or number of calls. Unknown concepts and ids that aren't an
	 * account (signed-out devices) are skipped.
	 */
	@Transactional
	public void record(UUID user, Collection<Long> concepts, Evidence evidence, Instant at) {
		// One at a time per person: two calls at once could each miss the other's evidence.
		if (jdbc.queryForList("SELECT 1 FROM users WHERE id = ? FOR UPDATE", user).isEmpty() || concepts.isEmpty()) {
			return;
		}
		Long[] ids = concepts.toArray(Long[]::new);
		jdbc.update("""
				INSERT INTO user_concept_evidence (user_id, concept_id, kind, at)
				SELECT ?, id, ?, ? FROM concepts WHERE id = ANY(?)
				ON CONFLICT (user_id, concept_id, kind) DO UPDATE SET at = excluded.at
				WHERE excluded.at > user_concept_evidence.at
				""", user, evidence.kind(), Timestamp.from(at), ids);

		Map<Long, Map<Evidence, Instant>> seen = new HashMap<>();
		jdbc.query("SELECT concept_id, kind, at FROM user_concept_evidence WHERE user_id = ? AND concept_id = ANY(?)", rs -> {
			seen.computeIfAbsent(rs.getLong(1), k -> new EnumMap<>(Evidence.class))
				.put(Evidence.of(rs.getString(2)), rs.getTimestamp(3).toInstant());
		}, user, ids);
		seen.forEach((concept, e) -> {
			var p = KnowledgeModel.direct(e);
			if (p.isEmpty()) {
				jdbc.update("DELETE FROM user_concept_knowledge WHERE user_id = ? AND concept_id = ?", user, concept);
				return;
			}
			Instant last = e.values().stream().max(Instant::compareTo).orElseThrow();
			jdbc.update("""
					INSERT INTO user_concept_knowledge (user_id, concept_id, p_known, updated_at) VALUES (?, ?, ?, ?)
					ON CONFLICT (user_id, concept_id) DO UPDATE SET p_known = excluded.p_known, updated_at = excluded.updated_at
					""", user, concept, p.getAsDouble(), Timestamp.from(last));
		});
	}

	/** p_known for the concepts there is evidence about, most recent first and at most 1,000. */
	public Map<Long, Double> direct(UUID user) {
		Map<Long, Double> out = new HashMap<>();
		jdbc.query("""
				SELECT concept_id, p_known::float8 FROM user_concept_knowledge WHERE user_id = ?
				ORDER BY updated_at DESC, concept_id LIMIT 1000""", rs -> {
			out.put(rs.getLong(1), rs.getDouble(2));
		}, user);
		return out;
	}

	/** The concepts they most recently showed they know at least a little, latest first. */
	public List<Long> latestKnown(UUID user, int limit) {
		return jdbc.queryForList("""
				SELECT concept_id FROM user_concept_knowledge WHERE user_id = ? AND p_known > ?::real
				ORDER BY updated_at DESC, concept_id LIMIT ?""", Long.class, user, KnowledgeModel.PRIOR, limit);
	}

	/** Changes whenever {@link #direct} may have. */
	public String version(UUID user) {
		return jdbc.queryForObject(
				"SELECT count(*) || '@' || coalesce(max(updated_at)::text, '') FROM user_concept_knowledge WHERE user_id = ?",
				String.class, user);
	}

	public List<Long> conceptsOf(UUID trail) {
		return jdbc.queryForList("SELECT concept_id FROM trail_steps WHERE trail_id = ? ORDER BY position", Long.class, trail);
	}
}
