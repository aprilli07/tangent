package dev.tangent.api.bridge;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** Reads the bridge cache the ML service writes. */
@Repository
public class BridgeRepository {

	private final JdbcTemplate jdbc;

	public BridgeRepository(JdbcTemplate jdbc) {
		this.jdbc = jdbc;
	}

	/** Bridges for each consecutive pair of the path, in order; {@code pending} where none is cached. */
	public List<Bridge> forPath(List<Long> path) {
		if (path.size() < 2) {
			return List.of();
		}
		Long[] src = path.subList(0, path.size() - 1).toArray(Long[]::new);
		Long[] dst = path.subList(1, path.size()).toArray(Long[]::new);
		Map<String, Bridge> found = new HashMap<>();
		jdbc.query("""
				SELECT b.src_concept_id, b.dst_concept_id, b.text
				FROM bridges b
				JOIN unnest(?::bigint[], ?::bigint[]) AS p(src, dst)
				  ON b.src_concept_id = p.src AND b.dst_concept_id = p.dst
				""", rs -> {
			long s = rs.getLong(1);
			long d = rs.getLong(2);
			found.put(s + ">" + d, Bridge.of(s, d, rs.getString(3)));
		}, src, dst);
		List<Bridge> out = new ArrayList<>(src.length);
		for (int i = 0; i < src.length; i++) {
			out.add(found.getOrDefault(src[i] + ">" + dst[i], Bridge.pending(src[i], dst[i])));
		}
		return out;
	}
}
