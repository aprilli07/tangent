package dev.tangent.api.event;

import java.util.List;
import java.util.function.Function;
import java.util.stream.Collectors;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/trending")
@Validated
public class TrendingController {

	private final TrendingCounter trending;
	private final ConceptRepository concepts;

	public TrendingController(TrendingCounter trending, ConceptRepository concepts) {
		this.trending = trending;
		this.concepts = concepts;
	}

	public record TrendingConcept(Concept concept, double score) {
	}

	/** What people on Tangent have been into lately. */
	@GetMapping
	public List<TrendingConcept> trending(@RequestParam(defaultValue = "24") @Min(1) @Max(TrendingCounter.MAX_HOURS) int hours,
			@RequestParam(defaultValue = "10") @Min(1) @Max(50) int limit) {
		var top = trending.top(hours, limit);
		var found = concepts.findAllById(top.stream().map(TrendingCounter.Trend::conceptId).toList())
			.stream()
			.collect(Collectors.toMap(Concept::id, Function.identity()));
		return top.stream()
			.filter(t -> found.containsKey(t.conceptId())) // the id came from a client, so it may not exist
			.map(t -> new TrendingConcept(found.get(t.conceptId()), t.score()))
			.toList();
	}
}
