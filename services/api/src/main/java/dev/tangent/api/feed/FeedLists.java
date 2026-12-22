package dev.tangent.api.feed;

import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import com.fasterxml.jackson.annotation.JsonInclude;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import tools.jackson.databind.ObjectMapper;

/** Remembers what each start screen offered, for training the ranker and for experiments. */
@Repository
class FeedLists {

	/** @param pick in an interleaved list, the order that picked it: a or b */
	record Item(UUID trailId, Map<String, Double> features, @JsonInclude(JsonInclude.Include.NON_NULL) String pick) {
	}

	private final JdbcTemplate jdbc;
	private final ObjectMapper json;

	FeedLists(JdbcTemplate jdbc, ObjectMapper json) {
		this.jdbc = jdbc;
		this.json = json;
	}

	/**
	 * @param user null for the selection everyone signed out gets
	 * @param ranker the model that ordered it or part of it, or null for the hand-written order
	 * @param experiment the test it was made for, or null
	 * @param arm the reader's group in that test, or null if it has none
	 */
	UUID save(UUID user, Long ranker, Long experiment, String arm, List<Item> items) {
		UUID id = UUID.randomUUID();
		jdbc.update("""
				INSERT INTO feed_lists (id, user_id, ranker_id, experiment_id, arm, items) VALUES (?, ?, ?, ?, ?, ?::jsonb)""",
				id, user, ranker, experiment, arm, json.writeValueAsString(items));
		return id;
	}

	Optional<Experiment> running() {
		return jdbc.query("SELECT id, name, kind, ranker_id FROM experiments WHERE stopped_at IS NULL",
				(r, i) -> new Experiment(r.getLong(1), r.getString(2), r.getString(3).equals("interleave"),
						r.getObject(4, Long.class)))
			.stream()
			.findFirst();
	}
}
