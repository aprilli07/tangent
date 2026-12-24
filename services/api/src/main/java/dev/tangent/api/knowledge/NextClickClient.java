package dev.tangent.api.knowledge;

import java.net.http.HttpClient;
import java.time.Duration;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.stream.Collectors;

import dev.tangent.api.config.TangentProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Asks the ML service which similar topics readers would most likely go on to. Its ranker learned that from
 * Wikipedia's clickstream: services/ml/tangent_ml/next_click.
 */
@Component
class NextClickClient {

	private static final Logger log = LoggerFactory.getLogger(NextClickClient.class);

	private final RestClient http;

	record Around(long source, List<Long> candidates) {
	}

	record Lists(List<Around> lists) {
	}

	NextClickClient(TangentProperties props) {
		// HTTP/1.1 for uvicorn, as in MlBridgeClient. Short waits: there is a rule to fall back on.
		var factory = new JdkClientHttpRequestFactory(
				HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofMillis(300)).build());
		factory.setReadTimeout(Duration.ofSeconds(2));
		this.http = RestClient.builder().baseUrl(props.mlBaseUrl()).requestFactory(factory).build();
	}

	/** The same candidates around each topic, likeliest first; empty if the ML service can't say. */
	Optional<Map<Long, List<Long>>> order(Map<Long, List<Long>> similar) {
		if (similar.isEmpty()) {
			return Optional.empty();
		}
		try {
			var asked = new Lists(similar.entrySet().stream().map(e -> new Around(e.getKey(), e.getValue())).toList());
			var answer = http.post().uri("/next-clicks").body(asked).retrieve().body(Lists.class);
			if (answer != null && answer.lists() != null) {
				var ordered = answer.lists().stream().collect(Collectors.toMap(Around::source, Around::candidates, (a, b) -> a));
				if (ordered.keySet().equals(similar.keySet()) && similar.entrySet()
					.stream()
					.allMatch(e -> new HashSet<>(e.getValue()).equals(new HashSet<>(ordered.get(e.getKey()))))) {
					return Optional.of(ordered);
				}
			}
			log.warn("The next-click ranker answered for other topics than asked; using the rule");
		}
		catch (RestClientException e) {
			log.warn("The next-click ranker can't be reached; using the rule: {}", e.getMessage());
		}
		return Optional.empty();
	}
}
