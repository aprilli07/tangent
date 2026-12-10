package dev.tangent.api.concept;

import java.util.List;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/concepts")
@Validated
public class ConceptController {

	private final ConceptRepository concepts;

	public ConceptController(ConceptRepository concepts) {
		this.concepts = concepts;
	}

	@GetMapping("/search")
	public List<Concept> search(@RequestParam @NotBlank String q,
			@RequestParam(defaultValue = "10") @Min(1) @Max(50) int limit) {
		return concepts.search(q, limit);
	}
}
