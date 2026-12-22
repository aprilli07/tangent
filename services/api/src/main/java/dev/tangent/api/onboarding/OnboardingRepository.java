package dev.tangent.api.onboarding;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.UUID;

import dev.tangent.api.knowledge.Evidence;
import dev.tangent.api.knowledge.KnowledgeRepository;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class OnboardingRepository {

	private final JdbcTemplate jdbc;
	private final KnowledgeRepository knowledge;

	public OnboardingRepository(JdbcTemplate jdbc, KnowledgeRepository knowledge) {
		this.jdbc = jdbc;
		this.knowledge = knowledge;
	}

	/** Slugs, always in the same order. */
	public List<String> interestsOf(UUID user) {
		return jdbc.queryForList("SELECT interest FROM user_interests WHERE user_id = ? ORDER BY interest", String.class, user);
	}

	/** Safe to repeat: the app sends the answers again if it didn't hear back. */
	@Transactional
	public void save(UUID user, Collection<String> interests, Collection<Long> known, Collection<Long> unknown) {
		jdbc.update("DELETE FROM user_interests WHERE user_id = ?", user);
		jdbc.update("INSERT INTO user_interests (user_id, interest) SELECT ?, unnest(?::text[])", user,
				interests.toArray(String[]::new));
		Instant now = Instant.now();
		knowledge.record(user, known, Evidence.SAYS_KNOWN, now);
		knowledge.record(user, unknown, Evidence.SAYS_NEW, now);
		jdbc.update("UPDATE users SET onboarded_at = coalesce(onboarded_at, now()) WHERE id = ?", user);
	}
}
