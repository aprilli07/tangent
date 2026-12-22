package dev.tangent.api.knowledge;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Collection;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** What each account knows: p_known per concept, in user_concept_knowledge. */
@Repository
public class KnowledgeRepository {

	/** People misjudge what they know, so neither answer is taken as certain. */
	public static final double SAYS_KNOWN = 0.9;
	public static final double SAYS_NEW = 0.1;

	private final JdbcTemplate jdbc;

	public KnowledgeRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/**
	 * The person said this about these concepts at this time. Their latest word wins, whatever order
	 * they arrive in, so replaying old events never undoes a newer answer. Unknown concepts and ids
	 * that aren't an account (signed-out devices) are skipped.
	 *
	 * @return how many concepts changed
	 */
	public int said(UUID user, Collection<Long> concepts, double pKnown, Instant at) {
		// A device whose clock runs ahead must not outrank every later answer.
		return jdbc.update("""
				INSERT INTO user_concept_knowledge (user_id, concept_id, p_known, updated_at)
				SELECT u.id, c.id, ?, least(?::timestamptz, now())
				FROM users u CROSS JOIN concepts c WHERE u.id = ? AND c.id = ANY(?)
				ON CONFLICT (user_id, concept_id) DO UPDATE SET p_known = excluded.p_known, updated_at = excluded.updated_at
				WHERE excluded.updated_at > user_concept_knowledge.updated_at
				""", pKnown, Timestamp.from(at), user, concepts.toArray(Long[]::new));
	}
}
