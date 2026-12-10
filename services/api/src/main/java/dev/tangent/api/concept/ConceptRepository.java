package dev.tangent.api.concept;

import java.util.List;
import java.util.Optional;

import dev.tangent.api.trail.ConceptGraph;
import dev.tangent.api.trail.Edge;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class ConceptRepository implements ConceptGraph {

	private final JdbcTemplate jdbc;

	public ConceptRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/** Fuzzy title search (pg_trgm), most popular first among close matches. */
	public List<Concept> search(String query, int limit) {
		return jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts
				WHERE title % ? OR title ILIKE ?
				ORDER BY similarity(title, ?) DESC, pageviews_30d DESC
				LIMIT ?
				""", Concept.ROW_MAPPER, query, query + "%", query, limit);
	}

	public Optional<Concept> findByTitle(String title) {
		return jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts WHERE title = ?
				""", Concept.ROW_MAPPER, title).stream().findFirst();
	}

	public List<Concept> findAllById(List<Long> ids) {
		if (ids.isEmpty()) {
			return List.of();
		}
		var rows = jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts WHERE id = ANY(?)
				""", Concept.ROW_MAPPER, (Object) ids.toArray(Long[]::new));
		// Preserve the caller's order (the trail order).
		return ids.stream()
			.flatMap(id -> rows.stream().filter(c -> c.id() == id).findFirst().stream())
			.toList();
	}

	/**
	 * Outgoing edges, merged across evidence sources. Clickstream is the strongest signal, so it
	 * dominates; wikidata and embedding edges fill gaps for less-visited concepts.
	 */
	@Override
	public List<Edge> neighbors(long conceptId, int limit) {
		return jdbc.query("""
				SELECT dst_id, SUM(CASE source
				                     WHEN 'clickstream' THEN weight
				                     WHEN 'wikidata'    THEN 0.5 * weight
				                     ELSE 0.25 * weight END) AS w
				FROM concept_edges
				WHERE src_id = ?
				GROUP BY dst_id
				ORDER BY w DESC
				LIMIT ?
				""", (rs, i) -> new Edge(rs.getLong("dst_id"), rs.getDouble("w")), conceptId, limit);
	}
}
