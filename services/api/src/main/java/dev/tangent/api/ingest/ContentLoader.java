package dev.tangent.api.ingest;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Consumes the media topics (tangent.topics.media-content: papers now, museum objects and videos
 * next) into content_items. Failures are retried, then parked on "<topic>-dlt".
 */
@Component
@ConditionalOnProperty(name = "tangent.loaders.content.enabled", havingValue = "true", matchIfMissing = true)
public class ContentLoader {

	private final ContentWriter writer;
	private final ObjectMapper json;

	public ContentLoader(ContentWriter writer, ObjectMapper json) {
		this.writer = writer;
		this.json = json;
	}

	@KafkaListener(id = "content-loader", topics = "#{'${tangent.topics.media-content}'.split(',')}",
			groupId = "tangent-content-loader")
	public void onMessage(ConsumerRecord<String, String> record) {
		writer.apply(json.readValue(record.value(), ContentNodeMessage.class), record.value());
	}
}
