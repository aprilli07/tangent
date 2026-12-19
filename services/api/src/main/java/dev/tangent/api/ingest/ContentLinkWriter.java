package dev.tangent.api.ingest;

import org.springframework.dao.TransientDataAccessResourceException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * Replaces the linker's links for one content item in content_concepts. Links a source gave itself
 * (method 'source': a Wikipedia article is its own concept) are never touched.
 */
@Component
public class ContentLinkWriter {

	private final JdbcTemplate jdbc;

	public ContentLinkWriter(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/** @return how many links were stored (links to concepts that no longer exist are dropped) */
	@Transactional
	public int apply(ContentLinkMessage m) {
		if (m.source() == null || m.source().isBlank() || m.externalId() == null || m.externalId().isBlank()) {
			// Not retryable (see KafkaErrorHandlingConfig): goes straight to the -dlt topic.
			throw new IllegalArgumentException("Link message without source or external_id");
		}
		Long contentId = jdbc.query("SELECT id FROM content_items WHERE source = ? AND external_id = ?",
				rs -> rs.next() ? rs.getLong(1) : null, m.source(), m.externalId());
		if (contentId == null) {
			// The linker and ContentLoader read the same topic; this one got there first. Retried.
			throw new TransientDataAccessResourceException(
					"Content " + m.source() + ":" + m.externalId() + " is not stored yet");
		}
		jdbc.update("DELETE FROM content_concepts WHERE content_id = ? AND method <> 'source'", contentId);
		int stored = 0;
		for (ContentLinkMessage.Link link : m.links()) {
			stored += jdbc.update("""
					INSERT INTO content_concepts (content_id, concept_id, confidence, method)
					SELECT ?, id, ?, ? FROM concepts WHERE id = ?
					ON CONFLICT (content_id, concept_id) DO NOTHING
					""", contentId, link.confidence(), link.method(), link.conceptId());
		}
		return stored;
	}
}
