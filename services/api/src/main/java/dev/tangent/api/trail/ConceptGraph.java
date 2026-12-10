package dev.tangent.api.trail;

import java.util.List;

/**
 * Read-only view of the concept graph. Backed by Postgres today; swap in an in-memory CSR
 * adjacency (top-N edges per node in primitive arrays) once the graph is loaded at startup.
 */
public interface ConceptGraph {

	/** Outgoing edges sorted by weight, strongest first. */
	List<Edge> neighbors(long conceptId, int limit);
}
