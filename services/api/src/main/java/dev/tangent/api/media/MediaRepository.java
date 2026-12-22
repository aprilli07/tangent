package dev.tangent.api.media;

import java.util.Collection;
import java.util.List;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** Items the entity linker attached to concepts (content_concepts), best first per concept and kind. */
@Repository
public class MediaRepository {

	private final JdbcTemplate jdbc;

	public MediaRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/**
	 * Up to {@code perKind} items of each kind for each concept, linked with at least
	 * {@code minConfidence}. Wikipedia articles are the concepts themselves, so they're left out,
	 * and so are videos YouTube hasn't confirmed for 30 days: its terms don't allow showing them.
	 */
	public List<Attachment> candidates(Collection<Long> conceptIds, int perKind, double minConfidence) {
		if (conceptIds.isEmpty()) {
			return List.of();
		}
		return jdbc.query("""
				SELECT * FROM (
				  SELECT ci.id, cc.concept_id, ci.source, ci.kind, ci.title, ci.description, ci.url, ci.media_url,
				         ci.license, ci.attribution, cc.confidence::float8 AS confidence,
				         row_number() OVER (PARTITION BY cc.concept_id, ci.kind
				                            ORDER BY cc.confidence DESC, ci.id) AS rank
				  FROM content_concepts cc JOIN content_items ci ON ci.id = cc.content_id
				  WHERE cc.concept_id = ANY (?) AND ci.source <> 'wikipedia' AND cc.confidence >= ?
				    AND (ci.source <> 'youtube' OR ci.refreshed_at > now() - interval '30 days')
				) best WHERE rank <= ?
				ORDER BY concept_id, confidence DESC, id
				""", (rs, i) -> new Attachment(rs.getLong("id"), rs.getLong("concept_id"), rs.getString("source"),
				rs.getString("kind"), rs.getString("title"), rs.getString("description"), rs.getString("url"),
				rs.getString("media_url"), rs.getString("license"), rs.getString("attribution"),
				rs.getDouble("confidence")),
				conceptIds.toArray(Long[]::new), minConfidence, perKind);
	}
}
