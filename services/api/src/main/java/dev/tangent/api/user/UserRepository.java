package dev.tangent.api.user;

import java.sql.Timestamp;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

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
		// A token outlives its account by up to an hour. It must not start a new one.
		if (token.getIssuedAt() != null && !jdbc.queryForList("SELECT 1 FROM deleted_ids WHERE id = ? AND deleted_at >= ?",
				token.getSubject(), Timestamp.from(token.getIssuedAt())).isEmpty()) {
			throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "This account was deleted");
		}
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

	/**
	 * Deletes the account and everything filed under it, including what its devices sent before signing in,
	 * unless someone else signed in on them too. Trails stay: they don't say who asked for them.
	 *
	 * @return the deleted user, or empty if there was none
	 */
	@Transactional
	public Optional<UUID> delete(Jwt token) {
		// Longer than the event log is kept.
		jdbc.update("DELETE FROM deleted_ids WHERE deleted_at < now() - interval '60 days'");
		String remember = "INSERT INTO deleted_ids (id) VALUES (?) ON CONFLICT (id) DO UPDATE SET deleted_at = now()";
		jdbc.update(remember, token.getSubject());
		var found = jdbc.queryForList("SELECT id FROM users WHERE auth_subject = ? FOR UPDATE", UUID.class, token.getSubject());
		if (found.isEmpty()) {
			return Optional.empty();
		}
		UUID user = found.getFirst();
		var ids = new ArrayList<>(jdbc.queryForList("""
				SELECT DISTINCT props->>'deviceId' FROM interaction_events e
				WHERE user_id = ? AND props->>'deviceId' IS NOT NULL AND NOT EXISTS (
				  SELECT 1 FROM interaction_events o
				  WHERE o.props->>'deviceId' = e.props->>'deviceId' AND o.user_id <> e.user_id)""", String.class, user));
		ids.add(user.toString());
		ids.forEach(id -> jdbc.update(remember, id));
		jdbc.update("DELETE FROM interaction_events WHERE user_id::text = ANY(?)", (Object) ids.toArray(String[]::new));
		jdbc.update("DELETE FROM users WHERE id = ?", user); // and by cascade what they know, like and were shown
		return Optional.of(user);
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
