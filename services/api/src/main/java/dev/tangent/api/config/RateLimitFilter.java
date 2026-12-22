package dev.tangent.api.config;

import java.io.IOException;
import java.time.Clock;
import java.util.concurrent.ConcurrentHashMap;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpMethod;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * Limits what one address can ask for per minute, before anything else is done with the request. Counted
 * in memory: there is one API server, and a restart may forget a minute. The address is the visitor's own
 * behind a reverse proxy too (server.forward-headers-strategy).
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
class RateLimitFilter extends OncePerRequestFilter {

	/** Far above what the app sends: at most 200 events. */
	static final int MAX_BODY = 256 * 1024;

	private record Minute(long number, ConcurrentHashMap<String, Integer> counts) {
	}

	private final TangentProperties.Limits limits;
	private final Clock clock;
	private volatile Minute current = new Minute(0, new ConcurrentHashMap<>());

	@Autowired
	RateLimitFilter(TangentProperties props) {
		this(props.limits(), Clock.systemUTC());
	}

	RateLimitFilter(TangentProperties.Limits limits, Clock clock) {
		this.limits = limits;
		this.clock = clock;
	}

	@Override
	protected boolean shouldNotFilter(HttpServletRequest request) {
		return !limits.enabled() || HttpMethod.OPTIONS.matches(request.getMethod());
	}

	@Override
	protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
			throws ServletException, IOException {
		if (request.getContentLengthLong() > MAX_BODY) {
			refuse(response, 413, "The request is too large");
			return;
		}
		if (request.getContentLengthLong() < 0 && request.getHeader("Transfer-Encoding") != null) {
			refuse(response, 411, "Say how long the request is");
			return;
		}
		long now = clock.millis();
		String who = request.getRemoteAddr();
		// The decoded path: an encoded letter must not get around the limit.
		boolean trail = "/api/trails/generate".equals(request.getServletPath());
		if (count(now / 60_000, who) > limits.requestsPerMinute()
				|| trail && count(now / 60_000, "trail " + who) > limits.trailsPerMinute()) {
			response.setHeader("Retry-After", String.valueOf(60 - now / 1000 % 60));
			refuse(response, 429, "Too many requests. Wait a minute and try again.");
			return;
		}
		chain.doFilter(request, response);
	}

	private int count(long number, String key) {
		Minute minute = current;
		if (minute.number() != number) {
			synchronized (this) {
				if (current.number() != number) {
					current = new Minute(number, new ConcurrentHashMap<>());
				}
				minute = current;
			}
		}
		return minute.counts().merge(key, 1, Integer::sum);
	}

	private static void refuse(HttpServletResponse response, int status, String detail) throws IOException {
		response.setStatus(status);
		response.setContentType("application/problem+json");
		response.getWriter().write("{\"status\":" + status + ",\"detail\":\"" + detail + "\"}");
	}
}
