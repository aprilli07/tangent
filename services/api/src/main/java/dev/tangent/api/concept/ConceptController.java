package dev.tangent.api.concept;

import java.util.List;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.HttpStatus;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/concepts")
@Validated
public class ConceptController {

	private final ConceptRepository concepts;

	public ConceptController(ConceptRepository concepts) {
		this.concepts = concepts;
	}

	@GetMapping("/search")
	public List<SearchResult> search(@RequestParam @NotBlank String q,
			@RequestParam(defaultValue = "10") @Min(1) @Max(50) int limit) {
		return concepts.search(q, limit);
	}

	/** Concepts closest in meaning (summary embeddings), whether or not readers click between them. */
	@GetMapping("/{id}/similar")
	public List<SimilarConcept> similar(@PathVariable long id,
			@RequestParam(defaultValue = "10") @Min(1) @Max(50) int limit) {
		var embedding = concepts.embeddingOf(id)
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "No concept with id " + id))
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.CONFLICT,
					"Concept " + id + " has no embedding yet (run pipelines/offline/embed_concepts.py)"));
		return concepts.nearest(embedding, id, limit);
	}
}
