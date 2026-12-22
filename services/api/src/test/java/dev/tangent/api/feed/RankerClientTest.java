package dev.tangent.api.feed;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import com.sun.net.httpserver.HttpServer;
import dev.tangent.api.config.TangentProperties;
import org.junit.jupiter.api.Test;

class RankerClientTest {

	/** The same request and answer as test_rank_endpoint in services/ml/tests/test_ranker.py. */
	@Test
	void asksForScoresAndGivesUpQuietly() throws Exception {
		var asked = new AtomicReference<String>();
		var answer = new AtomicReference<>("{\"scores\":[0.5,-1.0]}");
		var server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
		server.createContext("/rank", x -> {
			asked.set(new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
			byte[] body = answer.get().getBytes(StandardCharsets.UTF_8);
			x.getResponseHeaders().add("Content-Type", "application/json");
			x.sendResponseHeaders(200, body.length);
			x.getResponseBody().write(body);
			x.close();
		});
		server.start();
		var rows = List.of(Map.of("novelty", 0.9), Map.<String, Double>of());
		try {
			var client = new RankerClient(null,
					new TangentProperties("http://localhost:" + server.getAddress().getPort(), null, null, null, null));
			assertThat(client.scores(7, rows)).contains(List.of(0.5, -1.0));
			assertThat(asked.get()).isEqualTo("{\"model\":7,\"rows\":[{\"novelty\":0.9},{}]}");
			answer.set("{\"scores\":[0.5]}");
			assertThat(client.scores(7, rows)).isEmpty();
		}
		finally {
			server.stop(0);
		}
		assertThat(new RankerClient(null, new TangentProperties("http://localhost:1", null, null, null, null)).scores(7, rows)).isEmpty();
	}
}
