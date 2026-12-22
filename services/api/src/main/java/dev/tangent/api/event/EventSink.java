package dev.tangent.api.event;

import java.sql.Timestamp;
import java.time.Instant;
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
		store(json.readValue(record.value(), InteractionEvent.class).checked(), Instant.ofEpochMilli(record.timestamp()));
	}

	/**
	 * @param received when the API got it; if its sender was deleted since, it is not stored
	 * @return whether it was stored: not if it was already there
	 */
	public boolean store(InteractionEvent e, Instant received) {
		return jdbc.update("""
				INSERT INTO interaction_events (event_id, user_id, trail_id, concept_id, type, dwell_ms, occurred_at, props)
				SELECT ?::uuid, ?::uuid, ?::uuid, ?::bigint, ?, ?::int, ?::timestamptz, ?::jsonb
				WHERE NOT EXISTS (SELECT 1 FROM deleted_ids WHERE id = ? AND deleted_at >= ?)
				ON CONFLICT (event_id) DO NOTHING
				""", e.eventId(), e.userId(), e.trailId(), e.conceptId(), e.type(), e.dwellMs(),
				Timestamp.from(e.occurredAt()), json.writeValueAsString(e.props() == null ? Map.of() : e.props()),
				String.valueOf(e.userId()), Timestamp.from(received)) == 1;
	}
}
