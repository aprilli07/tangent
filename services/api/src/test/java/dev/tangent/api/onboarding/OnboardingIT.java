package dev.tangent.api.onboarding;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.options;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import dev.tangent.api.TestcontainersConfiguration;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;

/** Same properties as BridgeIT, to share its context. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class OnboardingIT {

	@Autowired
	WebApplicationContext context;

	@Autowired
	JdbcTemplate jdbc;

	private MockMvc mvc;

	@BeforeEach
	void setUp() {
		mvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
	}

	private long concept(String title) {
		return jdbc.queryForObject("""
				INSERT INTO concepts (title, summary) VALUES (?, 'x')
				ON CONFLICT (title) DO UPDATE SET summary = 'x' RETURNING id""", Long.class, title);
	}

	private ResultActions save(String subject, String body) throws Exception {
		return mvc.perform(put("/api/me/onboarding").with(jwt().jwt(t -> t.subject(subject)))
			.contentType(MediaType.APPLICATION_JSON)
			.content(body));
	}

	@Test
	void questionsAreOpenAndOnlyOfferTopicsWeHave() throws Exception {
		concept("Magnetar");
		concept("Roche limit");
		mvc.perform(get("/api/onboarding/interests")).andExpect(status().isOk())
			.andExpect(jsonPath("$[?(@.slug == 'space')].name").value("Space"))
			.andExpect(jsonPath("$[0].topics").doesNotExist());
		mvc.perform(get("/api/onboarding/cards").param("interests", "space")).andExpect(status().isOk())
			.andExpect(jsonPath("$.length()").value(2));
		mvc.perform(get("/api/onboarding/cards").param("interests", "nonsense")).andExpect(status().isBadRequest());
	}

	@Test
	void answersBecomeInitialKnowledgeAndCanBeSentAgain() throws Exception {
		long known = concept("Onboarding Known");
		long unknown = concept("Onboarding Unknown");
		mvc.perform(get("/api/me").with(jwt().jwt(t -> t.subject("onb-1"))))
			.andExpect(jsonPath("$.onboarded").value(false));

		save("onb-1", "{\"interests\":[\"space\",\"art\"],\"known\":[%d,999999999],\"unknown\":[%d]}".formatted(known, unknown))
			.andExpect(status().isNoContent());
		save("onb-1", "{\"interests\":[\"music\"],\"known\":[%d,%d],\"unknown\":[]}".formatted(known, unknown))
			.andExpect(status().isNoContent());

		mvc.perform(get("/api/me").with(jwt().jwt(t -> t.subject("onb-1"))))
			.andExpect(jsonPath("$.onboarded").value(true));
		assertThat(jdbc.queryForList("""
				SELECT interest FROM user_interests JOIN users ON id = user_id WHERE auth_subject = 'onb-1'""", String.class))
			.containsExactly("music");
		assertThat(jdbc.queryForList("""
				SELECT p_known::float8 FROM user_concept_knowledge JOIN users ON id = user_id
				WHERE auth_subject = 'onb-1'""", Double.class)).hasSize(2).allMatch(p -> Math.abs(p - 0.9) < 1e-6);
	}

	@Test
	void badAnswersAreRefusedAndSignedOutPeopleCannotSave() throws Exception {
		save("onb-2", "{\"interests\":[\"nonsense\"],\"known\":[],\"unknown\":[]}").andExpect(status().isBadRequest());
		save("onb-2", "{\"interests\":[],\"known\":[],\"unknown\":[]}").andExpect(status().isBadRequest());
		save("onb-2", "{\"interests\":[\"art\"],\"known\":[1],\"unknown\":[1]}").andExpect(status().isBadRequest());
		mvc.perform(put("/api/me/onboarding").contentType(MediaType.APPLICATION_JSON)
			.content("{\"interests\":[\"art\"],\"known\":[],\"unknown\":[]}")).andExpect(status().isUnauthorized());
	}

	@Test
	void theWebAppMaySaveFromTheBrowser() throws Exception {
		mvc.perform(options("/api/me/onboarding").header("Origin", "http://localhost:8081")
			.header("Access-Control-Request-Method", "PUT")
			.header("Access-Control-Request-Headers", "authorization,content-type")).andExpect(status().isOk());
	}
}
