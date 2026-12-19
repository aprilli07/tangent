package dev.tangent.api.config;

import java.util.Arrays;
import java.util.List;

import dev.tangent.api.trail.TrailScoring;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tangent")
public record TangentProperties(String mlBaseUrl, Topics topics, Trails trails) {

	/**
	 * @param mediaContent comma-separated topics of non-Wikipedia sources (papers, museum objects,
	 *        videos) that ContentLoader stores in content_items
	 * @param contentLinked the entity linker's output, which ContentLinkLoader stores in content_concepts
	 */
	public record Topics(String userEvents, String wikipediaContent, String mediaContent, String contentLinked) {

		public List<String> mediaContentTopics() {
			return mediaContent == null || mediaContent.isBlank() ? List.of()
					: Arrays.stream(mediaContent.split(",")).map(String::trim).filter(t -> !t.isEmpty()).toList();
		}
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
