package dev.tangent.api.event;

import java.sql.Timestamp;
import java.util.Map;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Keeps every event in interaction_events, once: a replayed event_id changes nothing. Failures are
 * retried, then parked on "user.events-dlt".
 */
@Component
@ConditionalOnProperty(name = "tangent.loaders.events.enabled", havingValue = "true", matchIfMissing = true)
public class EventSink {

	private final JdbcTemplate jdbc;
	private final ObjectMapper json;

	public EventSink(JdbcTemplate jdbc, ObjectMapper json) {
		this.jdbc = jdbc;
		this.json = json;
	}

	@KafkaListener(id = "event-sink", topics = "${tangent.topics.user-events}", groupId = "tangent-event-sink")
	public void onMessage(ConsumerRecord<String, String> record) {
		store(json.readValue(record.value(), InteractionEvent.class).checked());
	}

	/** @return whether the event was new */
	boolean store(InteractionEvent e) {
		return jdbc.update("""
				INSERT INTO interaction_events (event_id, user_id, trail_id, concept_id, type, dwell_ms, occurred_at, props)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?::jsonb)
				ON CONFLICT (event_id) DO NOTHING
				""", e.eventId(), e.userId(), e.trailId(), e.conceptId(), e.type(), e.dwellMs(),
				Timestamp.from(e.occurredAt()), json.writeValueAsString(e.props() == null ? Map.of() : e.props())) == 1;
	}
}
