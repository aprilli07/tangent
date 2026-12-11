package dev.tangent.api.ingest;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Mirror of services/ingest/tangent_ingest/models.py ContentNode. Field names stay snake_case on
 * the wire because the producers are Python.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ContentNodeMessage(
		String source,
		@JsonProperty("external_id") String externalId,
		String kind,
		String title,
		String summary,
		String description,
		String url,
		@JsonProperty("media_url") String mediaUrl,
		String license,
		String attribution,
		List<String> qids) {

	public ContentNodeMessage {
		qids = qids == null ? List.of() : List.copyOf(qids);
	}

	/** First Wikidata ID, if the source provided one. */
	public String primaryQid() {
		return qids.isEmpty() ? null : qids.getFirst();
	}
}
