package dev.tangent.api.bridge;

import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/bridges")
public class BridgeController {

	private final BridgeRepository bridges;
	private final MlBridgeClient ml;

	public BridgeController(BridgeRepository bridges, MlBridgeClient ml) {
		this.bridges = bridges;
		this.ml = ml;
	}

	/**
	 * The bridge for one hop. Cached ones return at once; otherwise this waits while the ML service
	 * generates it. 503 when it can't right now, so the app can retry later or show no bridge.
	 */
	@GetMapping
	public Bridge get(@RequestParam long src, @RequestParam long dst) {
		Bridge cached = bridges.forPath(List.of(src, dst)).getFirst();
		if (!"pending".equals(cached.status())) {
			return cached;
		}
		return ml.fetch(src, dst)
			.orElseThrow(() -> new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE,
					"Bridge text is unavailable right now"));
	}
}
