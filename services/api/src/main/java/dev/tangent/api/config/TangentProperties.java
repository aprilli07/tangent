package dev.tangent.api.config;

import dev.tangent.api.trail.TrailScoring;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tangent")
public record TangentProperties(String mlBaseUrl, Topics topics, Trails trails) {

	public record Topics(String userEvents, String wikipediaContent) {
	}

	/**
	 * @param inMemory serve trails from an in-memory snapshot of the graph (default true); Postgres
	 *        serves them while it loads, and always when this is false
	 */
	public record Trails(int beamWidth, int maxNeighbors, TrailScoring scoring, Boolean inMemory) {

		public Trails {
			if (scoring == null) {
				scoring = TrailScoring.NONE;
			}
			if (inMemory == null) {
				inMemory = true;
			}
		}
	}
}
