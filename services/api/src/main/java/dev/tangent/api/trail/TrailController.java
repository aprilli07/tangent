package dev.tangent.api.trail;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import dev.tangent.api.bridge.Bridge;
import dev.tangent.api.bridge.BridgeRepository;
import dev.tangent.api.bridge.MlBridgeClient;
import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.knowledge.KnowledgeService;
import dev.tangent.api.media.Attachment;
import dev.tangent.api.user.UserRepository;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/trails")
public class TrailController {

	private final ConceptRepository concepts;
	private final TrailBuilder builder;
	private final BridgeRepository bridges;
	private final MlBridgeClient ml;
	private final TrailRepository trails;
	private final KnowledgeService knowledge;
	private final UserRepository users;

	public TrailController(ConceptRepository concepts, TrailBuilder builder, BridgeRepository bridges, MlBridgeClient ml,
			TrailRepository trails, KnowledgeService knowledge, UserRepository users) {
		this.concepts = concepts;
		this.builder = builder;
		this.bridges = bridges;
		this.ml = ml;
		this.trails = trails;
		this.knowledge = knowledge;
		this.users = users;
	}

	public record GenerateRequest(@NotBlank String seedTitle, @Min(2) @Max(10) int length) {
	}

	/**
	 * @param id opens the same trail again: GET /api/trails/{id}, and /trail/{id} in the app
	 * @param breakdown how the score was made up; null when the trail is reopened by id
	 * @param bridges one per hop: {@code bridges[i]} explains {@code steps[i] → steps[i + 1]}. Uncached
	 *        ones are {@code pending} and already being generated; fetch them from /api/bridges.
	 * @param media one per step: a video, paper or museum object about {@code steps[i]}, or null
	 */
	public record TrailResponse(UUID id, String seed, List<Concept> steps, double score,
			TrailFinder.Breakdown breakdown, List<Bridge> bridges, List<Attachment> media) {
	}

	/** A trail from a seed concept ({@link TrailBuilder}). For someone signed in, steps they already know cost extra. */
	@PostMapping("/generate")
	public TrailResponse generate(@Valid @RequestBody GenerateRequest req, @AuthenticationPrincipal Jwt token) {
		Concept seed = concepts.findByTitle(req.seedTitle())
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Unknown concept: " + req.seedTitle()));
		Map<Long, Double> familiar = token == null ? Map.of() : knowledge.familiarity(users.idFor(token));
		var built = builder.build(seed.id(), req.length(), familiar)
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.UNPROCESSABLE_CONTENT,
					"Not enough outgoing links from " + seed.title() + " to build a trail"));
		UUID id = trails.save(seed.title(), built.score(), built.path());
		return respond(id, seed.title(), built.path(), built.score(), built.breakdown(), built.media());
	}

	/** A trail generated earlier, with the bridges written since. */
	@GetMapping("/{id}")
	public TrailResponse get(@PathVariable UUID id) {
		var saved = trails.find(id)
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "No trail " + id));
		if (concepts.findAllById(saved.path()).size() < saved.path().size()) { // made before a step was blocked
			throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Trail " + id + " is no longer available");
		}
		return respond(saved.id(), saved.seed(), saved.path(), saved.score(), null, builder.mediaFor(saved.path()));
	}

	private TrailResponse respond(UUID id, String seed, List<Long> path, double score,
			TrailFinder.Breakdown breakdown, List<Attachment> attached) {
		List<Bridge> hops = bridges.forPath(path);
		ml.prefetch(hops.stream().filter(b -> "pending".equals(b.status())).toList());
		return new TrailResponse(id, seed, concepts.findAllById(path), score, breakdown, hops, attached);
	}
}
