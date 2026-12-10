package dev.tangent.api.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tangent")
public record TangentProperties(String mlBaseUrl, Topics topics, Trails trails) {

	public record Topics(String userEvents, String wikipediaContent) {
	}

	public record Trails(int beamWidth, int maxNeighbors) {
	}
}
