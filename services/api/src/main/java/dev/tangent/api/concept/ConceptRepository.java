package dev.tangent.api.concept;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import dev.tangent.api.trail.ConceptGraph;
import dev.tangent.api.trail.ConceptFeatures;
import dev.tangent.api.trail.Edge;
import dev.tangent.api.trail.VectorMath;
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
	/**
	 * Titles for search-as-you-type: case-insensitive prefix matches, most clicked-through first (Wikipedia
	 * link clicks in and out: curiosity, not raw visits), then fuzzy matches (typos, plurals: "dogs" finds
	 * Dog) ranked by similarity with a nudge toward the same popularity. An exact title, or its singular,
	 * comes first.
	 */
	public List<Concept> search(String query, int limit) {
		String q = query.strip();
		String prefix = q.toLowerCase(java.util.Locale.ROOT).replace("\\", "\\\\").replace("%", "\\%")
			.replace("_", "\\_") + "%";
		String lower = q.toLowerCase(java.util.Locale.ROOT);
		String singular = lower.endsWith("s") ? lower.substring(0, lower.length() - 1) : lower;
		// fuzzy matching on one to three letters is slow and matches almost anything
		int fuzzyLimit = q.length() >= 4 ? limit : 0;
		return jdbc.query("""
				WITH exact AS (
				    SELECT id, -1 AS tier, 0::float8 AS rank FROM concepts
				    WHERE lower(title) IN (?, ?) AND excluded_reason IS NULL
				), prefix AS (
				    SELECT id, 0 AS tier, (coalesce(in_link_30d, 0) + coalesce(out_link_30d, 0))::float8 AS rank
				    FROM concepts WHERE lower(title) LIKE ? AND excluded_reason IS NULL
				    ORDER BY rank DESC, pageviews_30d DESC NULLS LAST LIMIT ?
				), fuzzy AS (
				    SELECT id, 1 AS tier, similarity(title, ?)
				        + 0.05 * ln(1 + coalesce(in_link_30d, 0) + coalesce(out_link_30d, 0)) AS rank
				    FROM concepts WHERE title % ? AND excluded_reason IS NULL
				    ORDER BY rank DESC LIMIT ?
				), best AS (
				    SELECT DISTINCT ON (id) id, tier, rank
				    FROM (SELECT * FROM exact UNION ALL SELECT * FROM prefix UNION ALL SELECT * FROM fuzzy) m
				    ORDER BY id, tier
				)
				SELECT c.id, c.qid, c.title, c.summary, c.thumbnail_url, c.pageviews_30d
				FROM best JOIN concepts c USING (id)
				ORDER BY best.tier, best.rank DESC
				LIMIT ?
				""", Concept.ROW_MAPPER, lower, singular, prefix, limit, q, q, fuzzyLimit, limit);
	}


	/** A usable concept by exact title; excluded ones (lists, dates, no summary) are not found. */
	public Optional<Concept> findByTitle(String title) {
		return jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts WHERE title = ? AND excluded_reason IS NULL
				""", Concept.ROW_MAPPER, title).stream().findFirst();
	}

	/** The usable concepts among these exact titles, in no particular order. */
	public List<Concept> findByTitles(List<String> titles) {
		return jdbc.query("""
				SELECT id, qid, title, summary, thumbnail_url, pageviews_30d
				FROM concepts WHERE title = ANY(?) AND excluded_reason IS NULL
				""", Concept.ROW_MAPPER, (Object) titles.toArray(String[]::new));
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
	 * For each of these concepts, the {@code each} usable ones closest in meaning: one HNSW search per
	 * concept, all in one query. Ones without an embedding are left out.
	 */
	@Transactional(readOnly = true)
	public Map<Long, List<Long>> similarTo(Collection<Long> ids, int each) {
		Map<Long, List<Long>> out = new HashMap<>();
		if (ids.isEmpty() || each <= 0) {
			return out;
		}
		jdbc.execute("SET LOCAL hnsw.iterative_scan = relaxed_order");
		jdbc.execute("SET LOCAL hnsw.ef_search = " + Math.max(40, 2 * each));
		jdbc.query("""
				SELECT c.id, near.id
				FROM concepts c CROSS JOIN LATERAL (
				    SELECT n.id FROM concepts n
				    WHERE n.excluded_reason IS NULL AND n.embedding IS NOT NULL AND n.id <> c.id
				    ORDER BY n.embedding <=> c.embedding
				    LIMIT ?
				) near
				WHERE c.id = ANY(?) AND c.embedding IS NOT NULL
				""", rs -> {
			out.computeIfAbsent(rs.getLong(1), k -> new ArrayList<>()).add(rs.getLong(2));
		}, each, ids.toArray(Long[]::new));
		return out;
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
				ORDER BY w DESC, e.dst_id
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
			out.put(rs.getLong("id"), new Features(bytes == null ? null : VectorMath.normalizeInPlace(decodeVector(bytes)),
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
}
