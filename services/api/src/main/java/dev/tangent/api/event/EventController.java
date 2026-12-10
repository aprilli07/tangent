package dev.tangent.api.event;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import dev.tangent.api.config.TangentProperties;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.ObjectMapper;

/**
 * Receives batched interaction events from the app and publishes them to Kafka. Consumers
 * update the knowledge model, trending counters and the durable events table.
 */
@RestController
@RequestMapping("/api/events")
public class EventController {

	public record InteractionEvent(@NotNull UUID eventId, UUID userId, UUID trailId, Long conceptId,
			@NotNull @Pattern(regexp = "card_view|know_it|go_deeper|branch|save|skip|share|trail_complete") String type,
			Integer dwellMs, @NotNull Instant occurredAt, Map<String, Object> props) {
	}

	public record Batch(@NotEmpty @Size(max = 200) List<@Valid InteractionEvent> events) {
	}

	private final KafkaTemplate<String, String> kafka;
	private final ObjectMapper json;
	private final String topic;

	public EventController(KafkaTemplate<String, String> kafka, ObjectMapper json, TangentProperties props) {
		this.kafka = kafka;
		this.json = json;
		this.topic = props.topics().userEvents();
	}

	@PostMapping
	@ResponseStatus(HttpStatus.ACCEPTED)
	public Map<String, Integer> ingest(@Valid @RequestBody Batch batch) {
		for (InteractionEvent e : batch.events()) {
			// Key by user so one user's events stay ordered within a partition.
			String key = e.userId() == null ? e.eventId().toString() : e.userId().toString();
			kafka.send(topic, key, json.writeValueAsString(e));
		}
		return Map.of("accepted", batch.events().size());
	}
}
