package dev.tangent.api.bridge;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;

import dev.tangent.api.config.TangentProperties;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Talks to the ML service, which generates bridges and writes them to the cache. Prefetching is
 * fire-and-forget on a virtual thread so a trail never waits on the LLM; when the ML service is
 * down, trails still work and cards just show no bridge.
 */
@Component
public class MlBridgeClient implements AutoCloseable {

	private static final Logger log = LoggerFactory.getLogger(MlBridgeClient.class);
	private static final Duration QUIET_FOR = Duration.ofMinutes(1);

	private final RestClient http;
	private final ExecutorService background = Executors.newVirtualThreadPerTaskExecutor();
	private final AtomicLong lastWarning = new AtomicLong();

	record MlBridge(long src_id, long dst_id, String status, String text) {
	}

	public MlBridgeClient(TangentProperties props) {
		// HTTP/1.1: uvicorn rejects the h2c upgrade the JDK client attempts on plain http, garbling the request.
		var httpClient = java.net.http.HttpClient.newBuilder()
			.version(java.net.http.HttpClient.Version.HTTP_1_1)
			.connectTimeout(Duration.ofSeconds(2))
			.build();
		var factory = new JdkClientHttpRequestFactory(httpClient);
		factory.setReadTimeout(Duration.ofSeconds(30)); // one LLM call, with retries on rate limits
		this.http = RestClient.builder().baseUrl(props.mlBaseUrl()).requestFactory(factory).build();
	}

	/** Asks the ML service to generate these bridges in the background. Never blocks or throws. */
	public void prefetch(List<Bridge> pending) {
		if (pending.isEmpty()) {
			return;
		}
		var pairs = pending.stream().map(b -> Map.of("src_id", b.srcId(), "dst_id", b.dstId())).toList();
		background.submit(() -> {
			try {
				http.post().uri("/bridges/prefetch").body(Map.of("pairs", pairs)).retrieve().toBodilessEntity();
			}
			catch (RestClientException e) {
				warnOccasionally("Bridge prefetch failed (is the ML service running?): " + e.getMessage());
			}
		});
	}

	/**
	 * The bridge, generated now if needed (about a second). Empty if the ML service can't produce
	 * one right now (down, no API key, spending cap reached); the caller treats that as no bridge.
	 */
	public Optional<Bridge> fetch(long srcId, long dstId) {
		try {
			MlBridge b = http.get().uri("/bridges/{src}/{dst}", srcId, dstId).retrieve().body(MlBridge.class);
			return Optional.ofNullable(b).map(x -> new Bridge(x.src_id(), x.dst_id(), x.status(), x.text()));
		}
		catch (HttpClientErrorException.NotFound e) {
			return Optional.of(Bridge.of(srcId, dstId, null));
		}
		catch (RestClientException e) {
			warnOccasionally("Bridge generation failed: " + e.getMessage());
			return Optional.empty();
		}
	}

	private void warnOccasionally(String message) {
		long now = System.nanoTime();
		long last = lastWarning.get();
		if (now - last > QUIET_FOR.toNanos() && lastWarning.compareAndSet(last, now)) {
			log.warn("{} (further failures are quiet for {} s)", message, QUIET_FOR.toSeconds());
		}
	}

	@Override
	public void close() {
		background.close();
	}
}
