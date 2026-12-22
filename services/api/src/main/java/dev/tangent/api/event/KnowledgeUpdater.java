package dev.tangent.api.event;

import java.time.Instant;
import java.util.List;

import dev.tangent.api.knowledge.Evidence;
import dev.tangent.api.knowledge.KnowledgeRepository;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/** Turns what signed-in people do into evidence of what they know. */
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
		// Saving, sharing and branching show interest, not knowledge.
		Evidence evidence = switch (e.type()) {
			case "know_it" -> Evidence.SAYS_KNOWN;
			case "card_view" -> Evidence.VIEWED;
			case "skip" -> Evidence.SKIPPED;
			case "go_deeper" -> Evidence.READ;
			case "trail_complete" -> Evidence.FINISHED;
			default -> null;
		};
		if (evidence == null || e.userId() == null) {
			return;
		}
		List<Long> concepts = evidence == Evidence.FINISHED && e.trailId() != null ? knowledge.conceptsOf(e.trailId())
				: e.conceptId() != null ? List.of(e.conceptId()) : List.of();
		// A device whose clock runs ahead must not outrank every later answer. When the event was
		// received, unlike the time now, is the same on a replay.
		Instant received = Instant.ofEpochMilli(record.timestamp());
		knowledge.record(e.userId(), concepts, evidence, e.occurredAt().isAfter(received) ? received : e.occurredAt());
	}
}
