package dev.tangent.api.ingest;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Consumes the entity linker's output (tangent.topics.content-linked) into content_concepts.
 * Failures are retried, then parked on "content.linked-dlt".
 */
@Component
@ConditionalOnProperty(name = "tangent.loaders.links.enabled", havingValue = "true", matchIfMissing = true)
public class ContentLinkLoader {

	private final ContentLinkWriter writer;
	private final ObjectMapper json;

	public ContentLinkLoader(ContentLinkWriter writer, ObjectMapper json) {
		this.writer = writer;
		this.json = json;
	}

	@KafkaListener(id = "content-link-loader", topics = "${tangent.topics.content-linked}",
			groupId = "tangent-content-link-loader")
	public void onMessage(ConsumerRecord<String, String> record) {
		writer.apply(json.readValue(record.value(), ContentLinkMessage.class));
	}
}
