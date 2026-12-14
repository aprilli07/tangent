package dev.tangent.api.bridge;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;

import dev.tangent.api.TestcontainersConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;

/**
 * The ML service points at a closed port here, as when it isn't running. The properties match
 * TrailRepositoryIT's exactly so both share one Spring context, and one set of containers, in CI.
 */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class BridgeIT {

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	BridgeRepository bridges;

	@Autowired
	BridgeController controller;

	private long concept(String title) {
		return jdbc.queryForObject("INSERT INTO concepts (title, summary) VALUES (?, 'x') RETURNING id", Long.class,
				title);
	}

	private void bridge(long src, long dst, String text) {
		jdbc.update("INSERT INTO bridges (src_concept_id, dst_concept_id, text, model) VALUES (?, ?, ?, 'test')", src,
				dst, text);
	}

	@Test
	void pathGetsOneBridgePerHopInOrderWithPendingGaps() {
		long a = concept("Bridge A");
		long b = concept("Bridge B");
		long c = concept("Bridge C");
		long d = concept("Bridge D");
		bridge(a, b, "A leads to B.");
		bridge(c, d, null); // the model found no connection
		bridge(b, a, "Reverse direction is a different bridge.");

		var hops = bridges.forPath(List.of(a, b, c, d));

		assertThat(hops).containsExactly(
				new Bridge(a, b, "ready", "A leads to B."),
				Bridge.pending(b, c),
				new Bridge(c, d, "none", null));
		assertThat(bridges.forPath(List.of(a))).isEmpty();
	}

	@Test
	void endpointServesCachedBridgesAndReports503WhenItCannotGenerate() {
		long a = concept("Endpoint A");
		long b = concept("Endpoint B");
		long c = concept("Endpoint C");
		bridge(a, b, "Cached.");

		assertThat(controller.get(a, b)).isEqualTo(new Bridge(a, b, "ready", "Cached."));
		assertThatThrownBy(() -> controller.get(b, c)).isInstanceOf(ResponseStatusException.class)
			.hasMessageContaining("503");
	}
}
