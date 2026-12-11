package dev.tangent.api.trail;

import java.util.Collection;
import java.util.Map;

/** What the trail scorer knows about a concept besides its links. */
public interface ConceptFeatures {

	/**
	 * @param vector unit-length summary embedding, or null if not embedded yet
	 * @param category head noun of the Wikipedia short description ("album", "sultan"), or null
	 */
	record Features(float[] vector, String category) {
	}

	/**
	 * Features for the given ids. Ids the store knows nothing about are left out of the map, and
	 * the scorer treats missing features as neutral (no penalty, no bonus).
	 */
	Map<Long, Features> features(Collection<Long> ids);

	/** For graphs without features: scoring falls back to edge weights alone. */
	ConceptFeatures NONE = ids -> Map.of();
}
