package dev.tangent.api.feed;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import tools.jackson.databind.ObjectMapper;

/** Remembers what each start screen offered, for training the ranker. */
@Repository
class FeedLists {

	record Item(UUID trailId, Map<String, Double> features) {
	}

	private final JdbcTemplate jdbc;
	private final ObjectMapper json;

	FeedLists(JdbcTemplate jdbc, ObjectMapper json) {
		this.jdbc = jdbc;
		this.json = json;
	}

	/**
	 * @param user null for the selection everyone signed out gets
	 * @param ranker the model that ordered it, or null for the hand-written order
	 */
	UUID save(UUID user, Long ranker, List<Item> items) {
		UUID id = UUID.randomUUID();
		jdbc.update("INSERT INTO feed_lists (id, user_id, ranker_id, items) VALUES (?, ?, ?, ?::jsonb)", id, user, ranker,
				json.writeValueAsString(items));
		return id;
	}
}
