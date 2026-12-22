package dev.tangent.api.onboarding;

import java.util.Collection;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class OnboardingRepository {

	/** People misjudge what they know, so neither answer is taken as certain. */
	static final double KNOWN = 0.9;
	static final double UNKNOWN = 0.1;

	private final JdbcTemplate jdbc;

	public OnboardingRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/** Safe to repeat: the app sends the answers again if it didn't hear back. */
	@Transactional
	public void save(UUID user, Collection<String> interests, Collection<Long> known, Collection<Long> unknown) {
		jdbc.update("DELETE FROM user_interests WHERE user_id = ?", user);
		jdbc.update("INSERT INTO user_interests (user_id, interest) SELECT ?, unnest(?::text[])", user,
				interests.toArray(String[]::new));
		setKnowledge(user, known, KNOWN);
		setKnowledge(user, unknown, UNKNOWN);
		jdbc.update("UPDATE users SET onboarded_at = coalesce(onboarded_at, now()) WHERE id = ?", user);
	}

	/** Ids that are no longer concepts are skipped. */
	private void setKnowledge(UUID user, Collection<Long> concepts, double pKnown) {
		jdbc.update("""
				INSERT INTO user_concept_knowledge (user_id, concept_id, p_known)
				SELECT ?, id, ? FROM concepts WHERE id = ANY(?)
				ON CONFLICT (user_id, concept_id) DO UPDATE SET p_known = excluded.p_known, updated_at = now()
				""", user, pKnown, concepts.toArray(Long[]::new));
	}
}
