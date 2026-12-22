package dev.tangent.api.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockFilterChain;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

class RateLimitFilterTest {

	private Instant now = Instant.parse("2026-12-22T10:00:20Z");
	private final Clock clock = new Clock() {
		@Override
		public Instant instant() {
			return now;
		}

		@Override
		public ZoneOffset getZone() {
			return ZoneOffset.UTC;
		}

		@Override
		public Clock withZone(java.time.ZoneId zone) {
			return this;
		}
	};
	private RateLimitFilter filter = new RateLimitFilter(new TangentProperties.Limits(true, 5, 2), clock);

	private MockHttpServletResponse send(String who, String path, int size) throws Exception {
		var request = new MockHttpServletRequest("POST", path);
		request.setServletPath(path);
		request.setRemoteAddr(who);
		request.setContent(new byte[size]);
		var response = new MockHttpServletResponse();
		filter.doFilter(request, response, new MockFilterChain());
		return response;
	}

	@Test
	void eachAddressGetsItsShareEveryMinute() throws Exception {
		for (int i = 0; i < 5; i++) {
			assertThat(send("a", "/api/events", 1).getStatus()).isEqualTo(200);
		}
		var refused = send("a", "/api/events", 1);
		assertThat(refused.getStatus()).isEqualTo(429);
		assertThat(refused.getHeader("Retry-After")).isEqualTo("40");
		assertThat(send("b", "/api/events", 1).getStatus()).isEqualTo(200);
		now = now.plus(Duration.ofSeconds(40));
		assertThat(send("a", "/api/events", 1).getStatus()).isEqualTo(200);
	}

	@Test
	void trailsHaveALowerLimit() throws Exception {
		send("a", "/api/trails/generate", 1);
		assertThat(send("a", "/api/trails/generate", 1).getStatus()).isEqualTo(200);
		assertThat(send("a", "/api/trails/generate", 1).getStatus()).isEqualTo(429);
		assertThat(send("a", "/api/feed", 0).getStatus()).isEqualTo(200);
	}

	@Test
	void hugeRequestsAreRefusedAndTheLimitsCanBeOff() throws Exception {
		assertThat(send("a", "/api/events", RateLimitFilter.MAX_BODY + 1).getStatus()).isEqualTo(413);
		filter = new RateLimitFilter(new TangentProperties.Limits(false, 0, 0), clock);
		assertThat(send("a", "/api/trails/generate", 1).getStatus()).isEqualTo(200);
	}
}
