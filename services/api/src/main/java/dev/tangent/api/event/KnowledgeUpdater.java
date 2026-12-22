package dev.tangent.api.event;

import java.util.List;

import dev.tangent.api.knowledge.KnowledgeRepository;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Turns "Know it" on a card into knowledge for signed-in people. What viewing, skipping and finishing
 * say about knowledge is the knowledge model's job (task 3.4).
 */
@Component
@ConditionalOnProperty(name = "tangent.loaders.events.enabled", havingValue = "true", matchIfMissing = true)
public class KnowledgeUpdater {

	private final KnowledgeRepository knowledge;
	private final ObjectMapper json;

	public KnowledgeUpdater(KnowledgeRepository knowledge, ObjectMapper json) {
		this.knowledge = knowledge;
		this.json = json;
	}

	@KafkaListener(id = "knowledge-updater", topics = "${tangent.topics.user-events}", groupId = "tangent-knowledge")
	public void onMessage(ConsumerRecord<String, String> record) {
		InteractionEvent e = json.readValue(record.value(), InteractionEvent.class).checked();
		if ("know_it".equals(e.type()) && e.userId() != null && e.conceptId() != null) {
			knowledge.said(e.userId(), List.of(e.conceptId()), KnowledgeRepository.SAYS_KNOWN, e.occurredAt());
		}
	}
}
