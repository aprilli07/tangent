package dev.tangent.api.concept;

import java.nio.ByteBuffer;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import dev.tangent.api.trail.ConceptGraph;
import dev.tangent.api.trail.ConceptFeatures;
import dev.tangent.api.trail.Edge;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class ConceptRepository implements ConceptGraph, ConceptFeatures {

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
	 * The concept's embedding in pgvector text form. Empty if the concept doesn't exist; holds a
	 * null if it exists but hasn't been embedded yet.
	 */
	public Optional<Optional<String>> embeddingOf(long id) {
		return jdbc.query("SELECT embedding::text AS e FROM concepts WHERE id = ?",
				(rs, i) -> Optional.ofNullable(rs.getString("e")), id).stream().findFirst();
	}

	/**
	 * Nearest usable concepts to an embedding, by cosine distance on the HNSW index. The filter on
	 * excluded concepts runs during the index scan (pgvector iterative scan), so filtering can't
	 * leave the result short; relaxed order is then fixed by the outer sort.
	 */
	@Transactional(readOnly = true)
	public List<SimilarConcept> nearest(String embedding, long excludeId, int limit) {
		jdbc.execute("SET LOCAL hnsw.iterative_scan = relaxed_order");
		jdbc.execute("SET LOCAL hnsw.ef_search = " + Math.max(40, 2 * limit));
		return jdbc.query("""
				SELECT * FROM (
				    SELECT id, title, summary, thumbnail_url, embedding <=> ?::halfvec AS distance
				    FROM concepts
				    WHERE excluded_reason IS NULL AND embedding IS NOT NULL AND id <> ?
				    ORDER BY embedding <=> ?::halfvec
				    LIMIT ?
				) t ORDER BY distance
				""", (rs, i) -> new SimilarConcept(rs.getLong("id"), rs.getString("title"), rs.getString("summary"),
				rs.getString("thumbnail_url"), 1 - rs.getDouble("distance")), embedding, excludeId, embedding, limit);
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

	/**
	 * Embeddings (as unit-length float arrays) and categories, for scoring trails in memory. Vectors
	 * come over in pgvector's binary form: JDBC sends a {@code real[]} as text, and parsing ~1,000
	 * x 384 floats per trail made scoring 7x slower than the search itself.
	 */
	@Override
	public Map<Long, Features> features(Collection<Long> ids) {
		Map<Long, Features> out = new HashMap<>();
		if (ids.isEmpty()) {
			return out;
		}
		jdbc.query("SELECT id, vector_send(embedding::vector) AS v, category FROM concepts WHERE id = ANY(?)", rs -> {
			byte[] bytes = rs.getBytes("v");
			out.put(rs.getLong("id"), new Features(bytes == null ? null : normalize(decodeVector(bytes)),
					rs.getString("category")));
		}, (Object) ids.toArray(Long[]::new));
		return out;
	}

	/** pgvector binary format: int16 dimensions, int16 unused, then big-endian float4s. */
	static float[] decodeVector(byte[] bytes) {
		ByteBuffer buf = ByteBuffer.wrap(bytes);
		int dims = buf.getShort();
		buf.getShort();
		float[] v = new float[dims];
		buf.asFloatBuffer().get(v);
		return v;
	}

	private static float[] normalize(float[] v) {
		double norm = 0;
		for (float x : v) {
			norm += x * x;
		}
		norm = Math.sqrt(norm);
		if (norm > 0) {
			for (int i = 0; i < v.length; i++) {
				v[i] = (float) (v[i] / norm);
			}
		}
		return v;
	}
}
