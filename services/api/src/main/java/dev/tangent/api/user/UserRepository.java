package dev.tangent.api.user;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.stereotype.Repository;

/** One row per person who has signed in. Emails stay with Supabase; nothing here needs them. */
@Repository
public class UserRepository {

	/** @param onboarded whether they have picked interests and sorted topics, on any device */
	public record User(UUID id, String displayName, boolean onboarded) {
	}

	private static final int MAX_NAME = 100;

	private final JdbcTemplate jdbc;

	public UserRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/** The token's user, created on their first visit and renamed if their Google name changed. */
	public User signedIn(Jwt token) {
		return jdbc.queryForObject("""
				INSERT INTO users (auth_subject, display_name) VALUES (?, ?)
				ON CONFLICT (auth_subject) DO UPDATE SET display_name = coalesce(excluded.display_name, users.display_name)
				RETURNING id, display_name, onboarded_at IS NOT NULL
				""", (rs, n) -> new User(rs.getObject(1, UUID.class), rs.getString(2), rs.getBoolean(3)), token.getSubject(), name(token));
	}

	/** Only the id: a read, unless this is their first visit. */
	public UUID idFor(Jwt token) {
		var id = jdbc.queryForList("SELECT id FROM users WHERE auth_subject = ?", UUID.class, token.getSubject());
		return id.isEmpty() ? signedIn(token).id() : id.getFirst();
	}

	/** Which of these ids are accounts. */
	public Set<UUID> accountsAmong(List<UUID> ids) {
		return ids.isEmpty() ? Set.of()
				: Set.copyOf(jdbc.queryForList("SELECT id FROM users WHERE id = ANY(?)", UUID.class, (Object) ids.toArray(UUID[]::new)));
	}

	private static String name(Jwt token) {
		if (token.getClaim("user_metadata") instanceof Map<?, ?> m && m.get("full_name") instanceof String name
				&& !name.isBlank()) {
			return name.strip().substring(0, Math.min(MAX_NAME, name.strip().length()));
		}
		return null;
	}
}
