package dev.tangent.api.onboarding;

import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ThreadLocalRandom;
import java.util.function.Function;
import java.util.stream.Collectors;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.user.UserRepository;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

/**
 * Onboarding: pick interests, then say which of about 15 topics you know. Both questions are open to
 * anyone; the answers need an account, so the app keeps them until the person signs in.
 */
@RestController
@Validated
public class OnboardingController {

	private final OnboardingTopics topics;
	private final ConceptRepository concepts;
	private final UserRepository users;
	private final OnboardingRepository answers;

	public OnboardingController(OnboardingTopics topics, ConceptRepository concepts, UserRepository users,
			OnboardingRepository answers) {
		this.topics = topics;
		this.concepts = concepts;
		this.users = users;
		this.answers = answers;
	}

	public record InterestOption(String slug, String name, String emoji) {
	}

	@GetMapping("/api/onboarding/interests")
	public List<InterestOption> interests() {
		return topics.all().stream().map(i -> new InterestOption(i.slug(), i.name(), i.emoji())).toList();
	}

	/** Topics to sort into "know it" and "new to me"; a different set each time. */
	@GetMapping("/api/onboarding/cards")
	public List<Concept> cards(@RequestParam @NotEmpty Set<String> interests,
			@RequestParam(defaultValue = "15") @Min(1) @Max(30) int count) {
		requireKnown(interests);
		var chosen = topics.all().stream().filter(i -> interests.contains(i.slug())).toList();
		var titles = chosen.stream().flatMap(i -> i.topics().stream()).flatMap(List::stream).toList();
		var found = concepts.findByTitles(titles).stream().collect(Collectors.toMap(Concept::title, Function.identity()));
		return OnboardingTopics.pick(chosen, found.keySet(), count, ThreadLocalRandom.current())
			.stream()
			.map(found::get)
			.toList();
	}

	public record Answers(@NotEmpty @Size(max = 50) Set<@NotNull String> interests,
			@NotNull @Size(max = 100) Set<@NotNull Long> known, @NotNull @Size(max = 100) Set<@NotNull Long> unknown) {
	}

	/** Saves the answers under the account. Doing onboarding again replaces the interests. */
	@PutMapping("/api/me/onboarding")
	@ResponseStatus(HttpStatus.NO_CONTENT)
	public void save(@Valid @RequestBody Answers body, @AuthenticationPrincipal Jwt token) {
		requireKnown(body.interests());
		var both = new HashSet<>(body.known());
		both.retainAll(body.unknown());
		if (!both.isEmpty()) {
			throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Both known and unknown: " + both);
		}
		answers.save(users.idFor(token), body.interests(), body.known(), body.unknown());
	}

	private void requireKnown(Set<String> interests) {
		interests.stream().filter(i -> !topics.known(i)).findFirst().ifPresent(i -> {
			throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "No interest called " + i);
		});
	}
}
