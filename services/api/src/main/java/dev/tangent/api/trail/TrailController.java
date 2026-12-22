package dev.tangent.api.trail;

import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import dev.tangent.api.bridge.Bridge;
import dev.tangent.api.bridge.BridgeRepository;
import dev.tangent.api.bridge.MlBridgeClient;
import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.concept.GraphSnapshotLoader;
import dev.tangent.api.config.TangentProperties;
import dev.tangent.api.knowledge.KnowledgeService;
import dev.tangent.api.media.Attachment;
import dev.tangent.api.media.MediaIndex;
import dev.tangent.api.media.MediaPicker;
import dev.tangent.api.media.MediaRepository;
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
	private final GraphSnapshotLoader snapshots;
	private final TangentProperties.Trails settings;
	private final BridgeRepository bridges;
	private final MlBridgeClient ml;
	private final TrailRepository trails;
	private final MediaRepository media;
	private final MediaIndex mediaIndex;
	private final KnowledgeService knowledge;
	private final UserRepository users;

	public TrailController(ConceptRepository concepts, GraphSnapshotLoader snapshots, TangentProperties props,
			BridgeRepository bridges, MlBridgeClient ml, TrailRepository trails, MediaRepository media,
			MediaIndex mediaIndex, KnowledgeService knowledge, UserRepository users) {
		this.concepts = concepts;
		this.snapshots = snapshots;
		this.settings = props.trails();
		this.bridges = bridges;
		this.ml = ml;
		this.trails = trails;
		this.media = media;
		this.mediaIndex = mediaIndex;
		this.knowledge = knowledge;
		this.users = users;
	}

	/** The in-memory snapshot when it's loaded, otherwise Postgres; both give identical trails. */
	private TrailFinder finder() {
		var m = settings.media();
		return snapshots.current()
			.map(g -> new TrailFinder(g, g, settings.scoring(), settings.beamWidth(), settings.maxNeighbors()))
			.orElseGet(() -> new TrailFinder(concepts, concepts, settings.scoring(), settings.beamWidth(),
					settings.maxNeighbors()))
			.withMedia(m.kindBonus() > 0 ? mediaIndex.fresh() : MediaKinds.NONE, m.kindBonus(), m.minKinds());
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

	/**
	 * A trail from a seed concept, scored on clicks and summary embeddings ({@link TrailFinder}), with
	 * an item attached to each step that has one. Of the search's best trails, the top one is taken
	 * unless it mixes fewer than {@code media.minKinds} kinds of media and another, scoring within
	 * {@code media.maxScoreLoss} of it, does. For someone signed in, steps they already know cost extra.
	 */
	@PostMapping("/generate")
	public TrailResponse generate(@Valid @RequestBody GenerateRequest req, @AuthenticationPrincipal Jwt token) {
		Concept seed = concepts.findByTitle(req.seedTitle())
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Unknown concept: " + req.seedTitle()));
		double novelty = this.settings.noveltyWeight();
		Map<Long, Double> familiar = token == null || novelty == 0 ? Map.of() : knowledge.familiarity(users.idFor(token));
		var best = finder().find(seed.id(), req.length(), familiar, novelty);
		if (best.isEmpty()) {
			throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_CONTENT,
					"Not enough outgoing links from " + seed.title() + " to build a trail");
		}
		var settings = this.settings.media();
		var ids = new LinkedHashSet<Long>();
		best.forEach(t -> ids.addAll(t.path()));
		List<Attachment> candidates = media.candidates(ids, settings.perKind(), settings.minConfidence());
		var top = best.getFirst();
		var chosen = top;
		var picked = MediaPicker.pick(top.path(), candidates, settings.minKinds());
		if (picked.kinds() < settings.minKinds()) {
			for (var other : best) {
				if (top.score() - other.score() > settings.maxScoreLoss()) {
					break;
				}
				var p = MediaPicker.pick(other.path(), candidates, settings.minKinds());
				if (p.kinds() >= settings.minKinds()) {
					chosen = other;
					picked = p;
					break;
				}
			}
		}
		UUID id = trails.save(seed.title(), chosen.score(), chosen.path());
		return respond(id, seed.title(), chosen.path(), chosen.score(), chosen.breakdown(), picked.media());
	}

	/** A trail generated earlier, with the bridges written since. */
	@GetMapping("/{id}")
	public TrailResponse get(@PathVariable UUID id) {
		var saved = trails.find(id)
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "No trail " + id));
		var settings = this.settings.media();
		var picked = MediaPicker.pick(saved.path(), media.candidates(saved.path(), settings.perKind(), settings.minConfidence()),
				settings.minKinds());
		return respond(saved.id(), saved.seed(), saved.path(), saved.score(), null, picked.media());
	}

	private TrailResponse respond(UUID id, String seed, List<Long> path, double score,
			TrailFinder.Breakdown breakdown, List<Attachment> attached) {
		List<Bridge> hops = bridges.forPath(path);
		ml.prefetch(hops.stream().filter(b -> "pending".equals(b.status())).toList());
		return new TrailResponse(id, seed, concepts.findAllById(path), score, breakdown, hops, attached);
	}
}
