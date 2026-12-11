package dev.tangent.api.trail;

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
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.HttpStatus;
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

	public TrailController(ConceptRepository concepts, GraphSnapshotLoader snapshots, TangentProperties props,
			BridgeRepository bridges, MlBridgeClient ml, TrailRepository trails) {
		this.concepts = concepts;
		this.snapshots = snapshots;
		this.settings = props.trails();
		this.bridges = bridges;
		this.ml = ml;
		this.trails = trails;
	}

	/** The in-memory snapshot when it's loaded, otherwise Postgres; both give identical trails. */
	private TrailFinder finder() {
		return snapshots.current()
			.map(g -> new TrailFinder(g, g, settings.scoring(), settings.beamWidth(), settings.maxNeighbors()))
			.orElseGet(() -> new TrailFinder(concepts, concepts, settings.scoring(), settings.beamWidth(),
					settings.maxNeighbors()));
	}

	public record GenerateRequest(@NotBlank String seedTitle, @Min(2) @Max(10) int length) {
	}

	/**
	 * @param id opens the same trail again: GET /api/trails/{id}, and /trail/{id} in the app
	 * @param breakdown how the score was made up; null when the trail is reopened by id
	 * @param bridges one per hop: {@code bridges[i]} explains {@code steps[i] → steps[i + 1]}. Uncached
	 *        ones are {@code pending} and already being generated; fetch them from /api/bridges.
	 */
	public record TrailResponse(UUID id, String seed, List<Concept> steps, double score,
			TrailFinder.Breakdown breakdown, List<Bridge> bridges) {
	}

	/**
	 * Phase-1 endpoint: a trail from a seed concept, scored on clicks and summary embeddings
	 * ({@link TrailFinder}). Personalization
	 * (known concepts), media attachments and bridge text are added in later phases.
	 */
	@PostMapping("/generate")
	public TrailResponse generate(@Valid @RequestBody GenerateRequest req) {
		Concept seed = concepts.findByTitle(req.seedTitle())
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Unknown concept: " + req.seedTitle()));
		var best = finder().find(seed.id(), req.length(), Map.of(), 0.0);
		if (best.isEmpty()) {
			throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_CONTENT,
					"Not enough outgoing links from " + seed.title() + " to build a trail");
		}
		var top = best.getFirst();
		UUID id = trails.save(seed.title(), top.score(), top.path());
		return respond(id, seed.title(), top.path(), top.score(), top.breakdown());
	}

	/** A trail generated earlier, with the bridges written since. */
	@GetMapping("/{id}")
	public TrailResponse get(@PathVariable UUID id) {
		var saved = trails.find(id)
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "No trail " + id));
		return respond(saved.id(), saved.seed(), saved.path(), saved.score(), null);
	}

	private TrailResponse respond(UUID id, String seed, List<Long> path, double score,
			TrailFinder.Breakdown breakdown) {
		List<Bridge> hops = bridges.forPath(path);
		ml.prefetch(hops.stream().filter(b -> "pending".equals(b.status())).toList());
		return new TrailResponse(id, seed, concepts.findAllById(path), score, breakdown, hops);
	}
}
