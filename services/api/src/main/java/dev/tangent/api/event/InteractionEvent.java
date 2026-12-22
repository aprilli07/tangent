package dev.tangent.api.event;

import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;

/**
 * One thing a person did, as the app sends it and as it is published to user.events.
 *
 * @param eventId made by the app, so a repeated event is recognised
 * @param userId their account, or the anonymous device id when signed out
 */
public record InteractionEvent(@NotNull UUID eventId, UUID userId, UUID trailId, Long conceptId,
		@NotNull @Pattern(regexp = "card_view|know_it|go_deeper|branch|save|skip|share|trail_complete"
				+ "|feed_view|feed_open|onboarding_start|onboarding_complete|onboarding_skip") String type,
		Integer dwellMs, @NotNull Instant occurredAt, Map<String, Object> props) {

	/**
	 * The same event under the signed-in account. The app sends its anonymous device id as userId;
	 * that moves to props.deviceId, which ties what was read before signing in to the account.
	 */
	InteractionEvent by(UUID account) {
		var tagged = new HashMap<String, Object>(props == null ? Map.of() : props);
		if (userId != null) {
			tagged.put("deviceId", userId.toString());
		}
		return new InteractionEvent(eventId, account, trailId, conceptId, type, dwellMs, occurredAt, tagged);
	}

	/** For consumers: a message that can't be used goes to the -dlt topic instead of being retried. */
	InteractionEvent checked() {
		if (eventId == null || type == null || occurredAt == null) {
			throw new IllegalArgumentException("Event without eventId, type or occurredAt");
		}
		return this;
	}
}
