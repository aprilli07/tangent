package dev.tangent.api.ingest;

import java.util.Set;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/**
 * Stores one non-Wikipedia ContentNode (paper, museum object, video) in content_items. Upsert on
 * (source, external_id), so replaying a topic or re-running a connector rewrites the same row.
 * Linking items to concepts is the entity linker's job (PLAN task 2.5), not this one's.
 */
@Component
public class ContentWriter {

	private static final Set<String> KINDS = Set.of("article", "video", "paper", "object");

	private final JdbcTemplate jdbc;

	public ContentWriter(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/** @param raw the message as received, kept whole for fields with no column of their own */
	public long apply(ContentNodeMessage m, String raw) {
		if ("wikipedia".equals(m.source())) {
			throw new IllegalArgumentException("Wikipedia nodes belong to SummaryLoader");
		}
		if (!KINDS.contains(m.kind()) || blank(m.source()) || blank(m.externalId()) || blank(m.title())
				|| blank(m.url())) {
			// Not retryable (see KafkaErrorHandlingConfig): goes straight to the -dlt topic.
			throw new IllegalArgumentException("Incomplete content node " + m.source() + ":" + m.externalId());
		}
		// updated_at moves only when something visible changed, so later jobs (embedding, linking)
		// can pick up just the rows that need it.
		return jdbc.queryForObject("""
				INSERT INTO content_items (source, external_id, kind, title, summary, description, url, media_url,
				                           license, attribution, raw, refreshed_at)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?::jsonb, coalesce((?::jsonb->>'fetched_at')::timestamptz, now()))
				ON CONFLICT (source, external_id) DO UPDATE
				SET kind = EXCLUDED.kind, title = EXCLUDED.title, summary = EXCLUDED.summary,
				    description = EXCLUDED.description, url = EXCLUDED.url, media_url = EXCLUDED.media_url,
				    license = EXCLUDED.license, attribution = EXCLUDED.attribution, raw = EXCLUDED.raw,
				    refreshed_at = EXCLUDED.refreshed_at,
				    updated_at = CASE
				        WHEN (content_items.title, content_items.summary, content_items.description, content_items.url,
				              content_items.media_url, content_items.license)
				             IS DISTINCT FROM
				             (EXCLUDED.title, EXCLUDED.summary, EXCLUDED.description, EXCLUDED.url,
				              EXCLUDED.media_url, EXCLUDED.license)
				        THEN now() ELSE content_items.updated_at END
				RETURNING id
				""", Long.class, m.source(), m.externalId(), m.kind(), m.title(), m.summary(), m.description(), m.url(),
				m.mediaUrl(), m.license(), m.attribution(), raw, raw);
	}

	private static boolean blank(String s) {
		return s == null || s.isBlank();
	}
}
