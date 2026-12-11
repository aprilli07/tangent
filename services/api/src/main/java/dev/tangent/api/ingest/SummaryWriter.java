package dev.tangent.api.ingest;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Applies one Wikipedia ContentNode to Postgres. Every statement is an idempotent upsert keyed on
 * stable IDs (concept title, source:external_id), so replaying the topic produces identical rows.
 */
@Component
public class SummaryWriter {

	public enum Outcome {
		UPDATED, UNKNOWN_CONCEPT
	}

	private final JdbcTemplate jdbc;

	public SummaryWriter(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	@Transactional
	public Outcome apply(ContentNodeMessage m) {
		if (!"wikipedia".equals(m.source())) {
			throw new IllegalArgumentException("SummaryWriter only handles wikipedia, got " + m.source());
		}

		// Only enrich concepts that are already in the graph; the clickstream job decides membership.
		// The QID is set only if no other concept already owns it (redirect titles can share one),
		// which keeps the UNIQUE(qid) constraint from failing the whole message. updated_at moves only
		// when the summary text changes: it is what `make embed` checks, so a re-fetch that brings the
		// same summary (to add a description, say) doesn't re-embed the concept.
		Long conceptId = jdbc.query("""
				UPDATE concepts c
				SET summary           = ?,
				    short_description = ?,
				    thumbnail_url     = ?,
				    qid = CASE
				            WHEN ?::text IS NULL THEN c.qid
				            WHEN EXISTS (SELECT 1 FROM concepts o WHERE o.qid = ? AND o.id <> c.id) THEN c.qid
				            ELSE ? END,
				    updated_at = CASE WHEN c.summary IS DISTINCT FROM ? THEN now() ELSE c.updated_at END
				WHERE c.title = ?
				RETURNING c.id
				""", rs -> rs.next() ? rs.getLong(1) : null,
				m.summary(), m.description(), m.mediaUrl(), m.primaryQid(), m.primaryQid(), m.primaryQid(),
				m.summary(), m.title());

		if (conceptId == null) {
			return Outcome.UNKNOWN_CONCEPT;
		}

		Long contentId = jdbc.queryForObject("""
				INSERT INTO content_items (source, external_id, kind, title, summary, url, media_url, license, attribution)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
				ON CONFLICT (source, external_id) DO UPDATE
				SET kind = EXCLUDED.kind, title = EXCLUDED.title, summary = EXCLUDED.summary, url = EXCLUDED.url,
				    media_url = EXCLUDED.media_url, license = EXCLUDED.license, attribution = EXCLUDED.attribution
				RETURNING id
				""", Long.class, m.source(), m.externalId(), m.kind(), m.title(), m.summary(), m.url(), m.mediaUrl(),
				m.license(), m.attribution());

		// The source itself tells us which concept this article is, so confidence is 1.
		jdbc.update("""
				INSERT INTO content_concepts (content_id, concept_id, confidence, method)
				VALUES (?, ?, 1.0, 'source')
				ON CONFLICT (content_id, concept_id) DO NOTHING
				""", contentId, conceptId);

		return Outcome.UPDATED;
	}
}
