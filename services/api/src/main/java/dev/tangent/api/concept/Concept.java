package dev.tangent.api.concept;

import org.springframework.jdbc.core.RowMapper;

public record Concept(long id, String qid, String title, String summary, String thumbnailUrl, long pageviews30d) {

	static final RowMapper<Concept> ROW_MAPPER = (rs, i) -> new Concept(rs.getLong("id"), rs.getString("qid"),
			rs.getString("title"), rs.getString("summary"), rs.getString("thumbnail_url"), rs.getLong("pageviews_30d"));
}
