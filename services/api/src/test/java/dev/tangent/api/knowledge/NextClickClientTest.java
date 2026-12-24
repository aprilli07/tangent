package dev.tangent.api.knowledge;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import com.sun.net.httpserver.HttpServer;
import dev.tangent.api.config.TangentProperties;
import org.junit.jupiter.api.Test;

class NextClickClientTest {

	private static NextClickClient client(int port) {
		return new NextClickClient(new TangentProperties("http://localhost:" + port, null, null, null, null));
	}

	@Test
	void takesTheRankersOrderOnlyIfItIsForTheTopicsAsked() throws Exception {
		var asked = new AtomicReference<String>();
		var answer = new AtomicReference<>("{\"lists\":[{\"source\":1,\"candidates\":[3,2]}]}");
		var server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
		server.createContext("/next-clicks", x -> {
			asked.set(new String(x.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
			byte[] body = answer.get().getBytes(StandardCharsets.UTF_8);
			x.getResponseHeaders().add("Content-Type", "application/json");
			x.sendResponseHeaders(200, body.length);
			x.getResponseBody().write(body);
			x.close();
		});
		server.start();
		var similar = Map.of(1L, List.of(2L, 3L));
		try {
			var client = client(server.getAddress().getPort());
			assertThat(client.order(similar)).contains(Map.of(1L, List.of(3L, 2L)));
			assertThat(asked.get()).isEqualTo("{\"lists\":[{\"source\":1,\"candidates\":[2,3]}]}");
			answer.set("{\"lists\":[{\"source\":1,\"candidates\":[3]}]}");
			assertThat(client.order(similar)).isEmpty();
			asked.set(null);
			assertThat(client.order(Map.of())).isEmpty();
			assertThat(asked.get()).isNull();
		}
		finally {
			server.stop(0);
		}
		assertThat(client(1).order(similar)).isEmpty();
	}
}
