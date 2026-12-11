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

	/**
	 * Fuzzy title search (pg_trgm) over usable concepts. Among close matches, rank by clicks within
	 * Wikipedia (in + onward), which tracks curiosity; raw visits reward search misfires like ".xxx".
	 */
	public List<Concept> search(String query, int limit) {
		return jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts
				WHERE (title % ? OR title ILIKE ?) AND excluded_reason IS NULL
				ORDER BY similarity(title, ?) DESC,
				         COALESCE(in_link_30d, 0) + COALESCE(out_link_30d, 0) DESC, pageviews_30d DESC
				LIMIT ?
				""", Concept.ROW_MAPPER, query, query + "%", query, limit);
	}

	/** A usable concept by exact title; excluded ones (lists, dates, no summary) are not found. */
	public Optional<Concept> findByTitle(String title) {
		return jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts WHERE title = ? AND excluded_reason IS NULL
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
	 * dominates; wikidata and embedding edges fill gaps for less-visited concepts. Edges into
	 * excluded concepts are skipped, so trails never step onto a list, a date or a page without a summary.
	 */
	@Override
	public List<Edge> neighbors(long conceptId, int limit) {
		return jdbc.query("""
				SELECT e.dst_id, SUM(CASE e.source
				                       WHEN 'clickstream' THEN e.weight
				                       WHEN 'wikidata'    THEN 0.5 * e.weight
				                       ELSE 0.25 * e.weight END) AS w
				FROM concept_edges e
				JOIN concepts c ON c.id = e.dst_id AND c.excluded_reason IS NULL
				WHERE e.src_id = ?
				GROUP BY e.dst_id
				ORDER BY w DESC
				LIMIT ?
				""", (rs, i) -> new Edge(rs.getLong("dst_id"), rs.getDouble("w")), conceptId, limit);
	}
}
