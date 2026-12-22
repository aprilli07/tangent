package dev.tangent.api.feed;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import dev.tangent.api.config.TangentProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/** Asks the ML service to score trails with the active ranker. Without one, nothing is asked. */
@Component
class RankerClient {

	private static final Logger log = LoggerFactory.getLogger(RankerClient.class);

	private final JdbcTemplate jdbc;
	private final RestClient http;

	record Request(long model, List<Map<String, Double>> rows) {
	}

	record Response(List<Double> scores) {
	}

	RankerClient(JdbcTemplate jdbc, TangentProperties props) {
		this.jdbc = jdbc;
		// HTTP/1.1 for uvicorn, as in MlBridgeClient. Short waits: the hand-written order is ready to use.
		var factory = new JdkClientHttpRequestFactory(
				HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofMillis(300)).build());
		factory.setReadTimeout(Duration.ofSeconds(1));
		this.http = RestClient.builder().baseUrl(props.mlBaseUrl()).requestFactory(factory).build();
	}

	Optional<Long> active() {
		return jdbc.queryForList("SELECT id FROM ranker_models WHERE active", Long.class).stream().findFirst();
	}

	/** One score per row, higher is better; empty if the ML service can't say. */
	Optional<List<Double>> scores(long model, List<Map<String, Double>> rows) {
		try {
			var answer = http.post().uri("/rank").body(new Request(model, rows)).retrieve().body(Response.class);
			if (answer != null && answer.scores() != null && answer.scores().size() == rows.size()) {
				return Optional.of(answer.scores());
			}
			log.warn("Ranker {} gave the wrong number of scores; using the hand-written order", model);
		}
		catch (RestClientException e) {
			log.warn("Ranker {} can't be reached; using the hand-written order: {}", model, e.getMessage());
		}
		return Optional.empty();
	}
}
