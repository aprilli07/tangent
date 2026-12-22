package dev.tangent.api.trail;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

/** Generated trails, kept so each has a URL (/trail/{id}) that reopens the same steps. */
@Repository
public class TrailRepository {

	public record Saved(UUID id, String seed, double score, List<Long> path) {
	}

	private final JdbcTemplate jdbc;

	public TrailRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	@Transactional
	public UUID save(String seed, double score, List<Long> path) {
		UUID id = UUID.randomUUID();
		// Don't wait for the WAL flush: a trail lost in a crash is just generated again, and waiting
		// for fsync on every trail made generate p95 go from 17 ms to 350+ ms under load (Docker on macOS).
		jdbc.execute("SET LOCAL synchronous_commit = off");
		// One round trip: the trail and its steps in a single statement.
		jdbc.update("""
				WITH t AS (INSERT INTO trails (id, kind, seed, score) VALUES (?, 'generated', ?, ?))
				INSERT INTO trail_steps (trail_id, position, concept_id)
				SELECT ?, ord - 1, concept_id FROM unnest(?::bigint[]) WITH ORDINALITY AS s(concept_id, ord)
				""", id, seed, score, id, path.toArray(Long[]::new));
		return id;
	}

	/**
	 * For trails made in advance: the same steps always get the same id, so making them again every
	 * night adds nothing.
	 */
	@Transactional
	public UUID saveOnce(String seed, double score, List<Long> path) {
		UUID id = UUID.nameUUIDFromBytes(path.toString().getBytes(StandardCharsets.UTF_8));
		jdbc.execute("SET LOCAL synchronous_commit = off");
		jdbc.update("""
				WITH t AS (INSERT INTO trails (id, kind, seed, score) VALUES (?, 'generated', ?, ?)
				           ON CONFLICT (id) DO NOTHING RETURNING id)
				INSERT INTO trail_steps (trail_id, position, concept_id)
				SELECT t.id, ord - 1, concept_id FROM t, unnest(?::bigint[]) WITH ORDINALITY AS s(concept_id, ord)
				""", id, seed, score, path.toArray(Long[]::new));
		return id;
	}

	public Optional<Saved> find(UUID id) {
		var trail = jdbc.query("SELECT seed, score FROM trails WHERE id = ?",
				(rs, n) -> new Object[] { rs.getString(1), rs.getDouble(2) }, id);
		if (trail.isEmpty()) {
			return Optional.empty();
		}
		List<Long> path = jdbc.queryForList(
				"SELECT concept_id FROM trail_steps WHERE trail_id = ? ORDER BY position", Long.class, id);
		return Optional.of(new Saved(id, (String) trail.getFirst()[0], (double) trail.getFirst()[1], path));
	}
}
