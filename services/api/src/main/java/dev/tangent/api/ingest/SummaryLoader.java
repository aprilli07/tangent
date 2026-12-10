package dev.tangent.api.ingest;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Consumes raw.content.wikipedia and writes summaries, thumbnails and QIDs onto concepts.
 * Failures are retried, then sent to raw.content.wikipedia-dlt (see KafkaErrorHandlingConfig).
 */
@Component
@ConditionalOnProperty(name = "tangent.loaders.summary.enabled", havingValue = "true", matchIfMissing = true)
public class SummaryLoader {

	private static final Logger log = LoggerFactory.getLogger(SummaryLoader.class);

	private final SummaryWriter writer;
	private final ObjectMapper json;

	public SummaryLoader(SummaryWriter writer, ObjectMapper json) {
		this.writer = writer;
		this.json = json;
	}

	@KafkaListener(id = "summary-loader", topics = "${tangent.topics.wikipedia-content}",
			groupId = "tangent-summary-loader")
	public void onMessage(ConsumerRecord<String, String> record) {
		ContentNodeMessage message = json.readValue(record.value(), ContentNodeMessage.class);
		SummaryWriter.Outcome outcome = writer.apply(message);
		if (outcome == SummaryWriter.Outcome.UNKNOWN_CONCEPT) {
			// Not an error: the connector may fetch titles outside the current graph.
			log.debug("Skipping '{}': not in the concept graph", message.title());
		}
	}
}
