package dev.tangent.api.trail;

import java.util.List;
import java.util.Map;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.concept.GraphSnapshotLoader;
import dev.tangent.api.config.TangentProperties;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.HttpStatus;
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

	public TrailController(ConceptRepository concepts, GraphSnapshotLoader snapshots, TangentProperties props) {
		this.concepts = concepts;
		this.snapshots = snapshots;
		this.settings = props.trails();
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

	public record TrailResponse(List<Concept> steps, double score, TrailFinder.Breakdown breakdown) {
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
		return new TrailResponse(concepts.findAllById(top.path()), top.score(), top.breakdown());
	}
}
