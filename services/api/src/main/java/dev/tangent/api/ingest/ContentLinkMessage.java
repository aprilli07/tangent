package dev.tangent.api.ingest;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Mirror of the entity linker's output (services/ml/tangent_ml/linker/worker.py): the concepts one
 * content item is about. An empty list means "about none of them" and clears earlier links.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record ContentLinkMessage(String source, @JsonProperty("external_id") String externalId, List<Link> links) {

	public ContentLinkMessage {
		links = links == null ? List.of() : List.copyOf(links);
	}

	@JsonIgnoreProperties(ignoreUnknown = true)
	public record Link(@JsonProperty("concept_id") long conceptId, double confidence, String method) {
	}
}
