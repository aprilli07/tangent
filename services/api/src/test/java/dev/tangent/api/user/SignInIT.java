package dev.tangent.api.user;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.options;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import dev.tangent.api.TestcontainersConfiguration;
import dev.tangent.api.config.TangentProperties;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.JwtRequestPostProcessor;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** Same properties as BridgeIT, to share its context. Token checking itself is in SecurityConfigTest. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class SignInIT {

	@Autowired
	WebApplicationContext context;

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	ConsumerFactory<String, String> consumers;

	@Autowired
	TangentProperties props;

	@Autowired
	ObjectMapper json;

	private MockMvc mvc;

	@BeforeEach
	void setUp() {
		mvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
	}

	private static JwtRequestPostProcessor person(String subject, String name) {
		return jwt().jwt(t -> t.subject(subject).claim("user_metadata", Map.of("full_name", name)));
	}

	@Test
	void firstVisitCreatesTheUserAndLaterOnesReuseIt() throws Exception {
		mvc.perform(get("/api/me").with(person("me-1", "Ada"))).andExpect(status().isOk())
			.andExpect(jsonPath("$.displayName").value("Ada"));
		mvc.perform(get("/api/me").with(person("me-1", "Ada Lovelace")))
			.andExpect(jsonPath("$.displayName").value("Ada Lovelace"));
		// A token without a name keeps the one we have.
		mvc.perform(get("/api/me").with(jwt().jwt(t -> t.subject("me-1"))))
			.andExpect(jsonPath("$.displayName").value("Ada Lovelace"));

		assertThat(jdbc.queryForObject("SELECT count(*) FROM users WHERE auth_subject = 'me-1'", Long.class)).isOne();
	}

	@Test
	void readingIsOpenButAccountsAndUnlistedPathsNeedASignIn() throws Exception {
		mvc.perform(get("/api/concepts/search").param("q", "abc")).andExpect(status().isOk());
		mvc.perform(get("/api/me")).andExpect(status().isUnauthorized());
		mvc.perform(get("/api/not-built-yet")).andExpect(status().isUnauthorized());
		for (String inside : List.of("metrics", "env", "info")) {
			mvc.perform(get("/actuator/" + inside)).andExpect(status().isUnauthorized());
			mvc.perform(get("/actuator/" + inside).with(person("me-1", "Ada"))).andExpect(status().isNotFound());
		}
		mvc.perform(get("/api/me").header("Authorization", "Bearer nonsense")).andExpect(status().isUnauthorized());
	}

	@Test
	void theWebAppMaySendItsToken() throws Exception {
		mvc.perform(options("/api/me").header("Origin", "http://localhost:8081")
			.header("Access-Control-Request-Method", "GET")
			.header("Access-Control-Request-Headers", "authorization"))
			.andExpect(status().isOk())
			.andExpect(header().string("Access-Control-Allow-Headers", "authorization"));
	}

	@Test
	void eventsGoUnderTheAccountWhenSignedInAndTheDeviceOtherwise() throws Exception {
		UUID device = UUID.randomUUID();
		String body = """
				{"events":[{"eventId":"%s","type":"card_view","userId":"%s","occurredAt":"2026-12-22T00:00:00Z","props":{"position":1}}]}""";
		UUID signedIn = UUID.randomUUID();
		UUID anonymous = UUID.randomUUID();
		mvc.perform(post("/api/events").with(person("reader", "Bo")).contentType(MediaType.APPLICATION_JSON)
			.content(body.formatted(signedIn, device))).andExpect(status().isAccepted());
		mvc.perform(post("/api/events").contentType(MediaType.APPLICATION_JSON)
			.content(body.formatted(anonymous, device))).andExpect(status().isAccepted());
		UUID account = jdbc.queryForObject("SELECT id FROM users WHERE auth_subject = 'reader'", UUID.class);

		JsonNode mine = published(signedIn);
		assertThat(mine.get("userId").asString()).isEqualTo(account.toString());
		assertThat(mine.get("props").get("deviceId").asString()).isEqualTo(device.toString());
		assertThat(mine.get("props").get("position").asInt()).isEqualTo(1);
		assertThat(published(anonymous).get("userId").asString()).isEqualTo(device.toString());

		// Signed out, nobody can file events under an account.
		mvc.perform(post("/api/events").contentType(MediaType.APPLICATION_JSON).content(body.formatted(UUID.randomUUID(), account)))
			.andExpect(status().isAccepted())
			.andExpect(jsonPath("$.accepted").value(0));
	}

	private JsonNode published(UUID eventId) {
		var settings = new java.util.Properties();
		settings.put(ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest");
		try (var consumer = consumers.createConsumer("test-" + UUID.randomUUID(), null, null, settings)) {
			consumer.subscribe(List.of(props.topics().userEvents()));
			long deadline = System.currentTimeMillis() + 20_000;
			while (System.currentTimeMillis() < deadline) {
				for (var record : consumer.poll(Duration.ofMillis(500))) {
					if (record.value().contains(eventId.toString())) { // other tests publish here too, some of it broken
						return json.readTree(record.value());
					}
				}
			}
		}
		throw new AssertionError("Event " + eventId + " was not published");
	}
}
