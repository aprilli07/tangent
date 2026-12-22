package dev.tangent.api.event;

import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;

import dev.tangent.api.config.TangentProperties;
import dev.tangent.api.user.UserRepository;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.ObjectMapper;

/**
 * Receives batched interaction events from the app and publishes them to Kafka. EventSink,
 * KnowledgeUpdater and TrendingCounter each read them from there.
 */
@RestController
@RequestMapping("/api/events")
public class EventController {

	public record Batch(@NotEmpty @Size(max = 200) List<@Valid InteractionEvent> events) {
	}

	private final KafkaTemplate<String, String> kafka;
	private final ObjectMapper json;
	private final String topic;
	private final UserRepository users;

	public EventController(KafkaTemplate<String, String> kafka, ObjectMapper json, TangentProperties props,
			UserRepository users) {
		this.kafka = kafka;
		this.json = json;
		this.topic = props.topics().userEvents();
		this.users = users;
	}

	@PostMapping
	@ResponseStatus(HttpStatus.ACCEPTED)
	public Map<String, Integer> ingest(@Valid @RequestBody Batch batch, @AuthenticationPrincipal Jwt token) {
		UUID account = token == null ? null : users.idFor(token);
		// Signed out, the id is the device's own. An account's would file events under someone else.
		var accounts = account != null ? Set.<UUID>of()
				: users.accountsAmong(batch.events().stream().map(InteractionEvent::userId).filter(Objects::nonNull).distinct().toList());
		int accepted = 0;
		for (InteractionEvent sent : batch.events()) {
			if (sent.userId() != null && accounts.contains(sent.userId())) {
				continue;
			}
			accepted++;
			InteractionEvent e = account == null ? sent : sent.by(account);
			// Key by user so one user's events stay ordered within a partition.
			String key = e.userId() == null ? e.eventId().toString() : e.userId().toString();
			kafka.send(topic, key, json.writeValueAsString(e));
		}
		return Map.of("accepted", accepted);
	}
}
