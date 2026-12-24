package dev.tangent.api.knowledge;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.concept.GraphSnapshotLoader;
import dev.tangent.api.config.TangentProperties;
import org.springframework.stereotype.Service;

/** {@link KnowledgeModel} on a person's stored knowledge and the concept graph. */
@Service
public class KnowledgeService {

	/** Similar topics are looked up for this many of the ones they met last: one index search each. */
	private static final int LOOK_AROUND = 20;

	private final KnowledgeRepository knowledge;
	private final ConceptRepository concepts;
	private final GraphSnapshotLoader snapshots;
	private final NextClickClient nextClick;
	private final int similarEach;

	KnowledgeService(KnowledgeRepository knowledge, ConceptRepository concepts, GraphSnapshotLoader snapshots,
			NextClickClient nextClick, TangentProperties props) {
		this.knowledge = knowledge;
		this.concepts = concepts;
		this.snapshots = snapshots;
		this.nextClick = nextClick;
		this.similarEach = props.trails().similarNeighbors();
	}

	/**
	 * How familiar concepts are to this person, for the trail search's novelty cost: 0 for anything
	 * unknown (left out), towards 1 for what they surely know.
	 */
	public Map<Long, Double> familiarity(UUID user) {
		var direct = knowledge.direct(user);
		var estimates = snapshots.current()
			.map(g -> KnowledgeModel.spread(direct, g, g))
			.orElseGet(() -> KnowledgeModel.spread(direct, concepts, concepts));
		Map<Long, Double> out = new HashMap<>();
		estimates.forEach((id, p) -> {
			double familiar = KnowledgeModel.beyondPrior(p);
			if (familiar > 0) {
				out.put(id, familiar);
			}
		});
		return out;
	}

	/**
	 * @param because title of the concept they know that leads to this one
	 * @param byMeaning found only by a similar summary: no link leads from that one to this
	 * @param becausePKnown how likely they are to know that one: less if they have only read its card
	 */
	public record Suggestion(Concept concept, String because, boolean byMeaning, double becausePKnown,
			double pKnown) {
	}

	/**
	 * Concepts that are probably new to this person, next to ones they know: linked in the graph, or close
	 * in meaning to one of the last {@link #LOOK_AROUND} and, of those, likely to be clicked by readers. Empty
	 * until we know some.
	 */
	public List<Suggestion> frontier(UUID user, int limit) {
		var direct = knowledge.direct(user);
		var near = similarEach == 0 ? Map.<Long, List<Long>>of()
				: concepts.similarTo(knowledge.latestKnown(user, LOOK_AROUND), similarEach);
		var ranked = nextClick.order(near);
		var similar = ranked.orElse(near);
		var next = snapshots.current()
			.map(g -> KnowledgeModel.frontier(direct, g, g, similar, ranked.isPresent(), limit))
			.orElseGet(() -> KnowledgeModel.frontier(direct, concepts, concepts, similar, ranked.isPresent(), limit));
		var ids = next.stream().flatMap(n -> Stream.of(n.conceptId(), n.because())).distinct().toList();
		var byId = concepts.findAllById(ids).stream().collect(Collectors.toMap(Concept::id, c -> c));
		return next.stream()
			.filter(n -> byId.containsKey(n.conceptId()) && byId.containsKey(n.because()))
			.map(n -> new Suggestion(byId.get(n.conceptId()), byId.get(n.because()).title(), n.byMeaning(),
					direct.get(n.because()), n.pKnown()))
			.toList();
	}
}
