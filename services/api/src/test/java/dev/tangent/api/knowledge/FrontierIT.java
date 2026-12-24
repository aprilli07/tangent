package dev.tangent.api.knowledge;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

import dev.tangent.api.TestcontainersConfiguration;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;

/** Same properties as BridgeIT, to share its context. */
@Import(TestcontainersConfiguration.class)
@SpringBootTest(properties = { "tangent.ml-base-url=http://localhost:1", "tangent.trails.in-memory=false" })
class FrontierIT {

	@Autowired
	WebApplicationContext context;

	@Autowired
	JdbcTemplate jdbc;

	@Autowired
	KnowledgeRepository knowledge;

	private MockMvc mvc;

	@BeforeEach
	void setUp() {
		mvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
	}

	/** Similarity to a "Frontier" concept made with 1 is {@code x}. */
	private long concept(String title, double x) {
		return concept(title, x, 20);
	}

	private long concept(String title, double x, int axis) {
		var v = new StringBuilder("[").repeat("0,", axis).append(x + "," + Math.sqrt(1 - x * x));
		v.repeat(",0", 382 - axis).append(']'); // each test has two dimensions to itself
		return jdbc.queryForObject("INSERT INTO concepts (title, summary, embedding) VALUES (?, 'x', ?::halfvec) RETURNING id",
				Long.class, title, v.toString());
	}

	private void edge(long src, long dst, double weight) {
		jdbc.update("INSERT INTO concept_edges (src_id, dst_id, source, weight) VALUES (?, ?, 'clickstream', ?)", src, dst, weight);
	}

	@Test
	void suggestsTopicsNextToKnownOnesAndSteersTrailsPastFamiliarOnes() throws Exception {
		long seed = concept("Frontier Seed", 1);
		long popular = concept("Frontier Popular", 0.75);
		long other = concept("Frontier Other", 0.74);
		edge(seed, popular, 0.6);
		edge(seed, other, 0.4);
		var reader = jwt().jwt(t -> t.subject("frontier-1"));
		mvc.perform(get("/api/me/frontier").with(reader)).andExpect(status().isOk()).andExpect(jsonPath("$").isEmpty());
		UUID user = jdbc.queryForObject("SELECT id FROM users WHERE auth_subject = 'frontier-1'", UUID.class);

		knowledge.record(user, List.of(seed, popular), Evidence.SAYS_KNOWN, Instant.now());

		mvc.perform(get("/api/me/frontier").with(reader))
			.andExpect(jsonPath("$.length()").value(1))
			.andExpect(jsonPath("$[0].concept.title").value("Frontier Other"))
			.andExpect(jsonPath("$[0].because").value("Frontier Seed"));
		mvc.perform(get("/api/me/frontier")).andExpect(status().isUnauthorized());

		var trail = post("/api/trails/generate").contentType(MediaType.APPLICATION_JSON)
			.content("{\"seedTitle\":\"Frontier Seed\",\"length\":2}");
		mvc.perform(trail).andExpect(jsonPath("$.steps[1].title").value("Frontier Popular"));
		mvc.perform(post("/api/trails/generate").with(reader).contentType(MediaType.APPLICATION_JSON)
			.content("{\"seedTitle\":\"Frontier Seed\",\"length\":2}"))
			.andExpect(jsonPath("$.steps[1].title").value("Frontier Other"));
		assertThat(knowledge.direct(user)).containsOnlyKeys(seed, popular);
	}

	@Test
	void suggestsTopicsCloseInMeaningThatNothingLinksTo() throws Exception {
		long known = concept("Frontier Island", 1, 22); // no links at all
		concept("Frontier Lagoon", 0.72, 22);
		var reader = jwt().jwt(t -> t.subject("frontier-2"));
		mvc.perform(get("/api/me/frontier").with(reader)).andExpect(status().isOk());
		UUID user = jdbc.queryForObject("SELECT id FROM users WHERE auth_subject = 'frontier-2'", UUID.class);
		knowledge.record(user, List.of(known), Evidence.SAYS_KNOWN, Instant.now());

		mvc.perform(get("/api/me/frontier?limit=50").with(reader))
			.andExpect(jsonPath("$[?(@.concept.title == 'Frontier Lagoon')].because").value("Frontier Island"))
			.andExpect(jsonPath("$[?(@.concept.title == 'Frontier Lagoon')].byMeaning").value(true));

		// Said to be new, or barely touched on: nothing to look around from.
		assertThat(knowledge.latestKnown(user, 5)).containsExactly(known);
		knowledge.record(user, List.of(known), Evidence.SAYS_NEW, Instant.now().plusSeconds(1));
		assertThat(knowledge.latestKnown(user, 5)).isEmpty();
	}
}
