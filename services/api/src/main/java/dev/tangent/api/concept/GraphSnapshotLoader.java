package dev.tangent.api.concept;

import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicReference;

import dev.tangent.api.config.TangentProperties;
import dev.tangent.api.trail.InMemoryGraph;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Loads the trail graph and scoring features from Postgres into an {@link InMemoryGraph} after
 * startup, off the request path. Until the first snapshot is ready, {@link #current()} is empty
 * and trails are served from Postgres, so the API is usable immediately. Postgres stays the source
 * of truth: {@link #reload()} builds a fresh snapshot and swaps it in atomically.
 */
@Component
public class GraphSnapshotLoader implements HealthIndicator {

	private static final Logger log = LoggerFactory.getLogger(GraphSnapshotLoader.class);
	private static final int FETCH_SIZE = 10_000;

	// Same weighting and filters as ConceptRepository.neighbors(), for every source at once, with
	// the same tie-break so both paths pick identical edges.
	private static final String EDGES = """
			SELECT src_id, dst_id, w FROM (
			  SELECT src_id, dst_id, w,
			         row_number() OVER (PARTITION BY src_id ORDER BY w DESC, dst_id) AS rn
			  FROM (
			    SELECT e.src_id, e.dst_id, SUM(CASE e.source
			                                     WHEN 'clickstream' THEN e.weight
			                                     WHEN 'wikidata'    THEN 0.5 * e.weight
			                                     ELSE 0.25 * e.weight END) AS w
			    FROM concept_edges e
			    JOIN concepts s ON s.id = e.src_id AND s.excluded_reason IS NULL
			    JOIN concepts c ON c.id = e.dst_id AND c.excluded_reason IS NULL
			    GROUP BY e.src_id, e.dst_id) g) r
			WHERE rn <= ?
			ORDER BY src_id, w DESC, dst_id
			""";

	private final JdbcTemplate jdbc;
	private final TransactionTemplate readOnly;
	private final boolean enabled;
	private final int maxNeighbors;
	private final AtomicReference<InMemoryGraph> snapshot = new AtomicReference<>();
	private volatile String state = "not loaded";
	private volatile Duration lastLoad;

	public GraphSnapshotLoader(JdbcTemplate jdbc, PlatformTransactionManager tx, TangentProperties props) {
		// A separate template so rows stream in batches; Postgres only uses a cursor inside a transaction.
		this.jdbc = new JdbcTemplate(jdbc.getDataSource());
		this.jdbc.setFetchSize(FETCH_SIZE);
		this.readOnly = new TransactionTemplate(tx);
		this.readOnly.setReadOnly(true);
		this.enabled = props.trails().inMemory();
		this.maxNeighbors = props.trails().maxNeighbors();
	}

	/** The latest snapshot, or empty while the first one is loading (or if disabled). */
	public Optional<InMemoryGraph> current() {
		return Optional.ofNullable(snapshot.get());
	}

	@EventListener(ApplicationReadyEvent.class)
	public void loadInBackground() {
		if (!enabled) {
			state = "disabled";
			return;
		}
		Thread.ofPlatform().name("graph-snapshot-loader").daemon().start(() -> {
			try {
				reload();
			}
			catch (RuntimeException e) {
				state = "failed: " + e.getMessage();
				log.error("Loading the in-memory graph failed; trails keep using Postgres", e);
			}
			warmIndex();
		});
	}

	/** Reads the vector index into the system's file cache: cold, the first person's start screen took seconds longer. */
	void warmIndex() {
		long start = System.nanoTime();
		try {
			Long pages = jdbc.queryForObject("SELECT pg_prewarm('concepts_embedding_hnsw', 'read')", Long.class);
			log.info("Vector index: {} MB read in {} ms", pages * 8 / 1024, (System.nanoTime() - start) / 1_000_000);
		}
		catch (RuntimeException e) {
			log.warn("Couldn't read the vector index ahead of time; the first searches will be slower", e);
		}
	}

	/** Builds a new snapshot from Postgres and swaps it in. Blocking; safe to call while serving. */
	public synchronized InMemoryGraph reload() {
		state = "loading";
		long start = System.nanoTime();
		InMemoryGraph graph = readOnly.execute(status -> build());
		lastLoad = Duration.ofNanos(System.nanoTime() - start);
		snapshot.set(graph);
		state = "loaded";
		log.info("In-memory graph: {} concepts, {} edges, ~{} MB, loaded in {} ms", graph.nodeCount(),
				graph.edgeCount(), graph.approximateBytes() / (1 << 20), lastLoad.toMillis());
		return graph;
	}

	private InMemoryGraph build() {
		Integer dims = jdbc.queryForObject(
				"SELECT vector_dims(embedding) FROM concepts WHERE embedding IS NOT NULL LIMIT 1", Integer.class);
		var builder = new InMemoryGraph.Builder(dims == null ? 0 : dims, maxNeighbors);
		jdbc.query("""
				SELECT id, halfvec_send(embedding) AS v, category
				FROM concepts WHERE excluded_reason IS NULL ORDER BY id
				""", rs -> {
			byte[] v = rs.getBytes("v");
			builder.node(rs.getLong("id"), v == null ? null : decodeHalfvec(v), rs.getString("category"));
		});
		jdbc.query(EDGES, rs -> {
			builder.edge(rs.getLong("src_id"), rs.getLong("dst_id"), rs.getDouble("w"));
		}, maxNeighbors);
		return builder.build();
	}

	/** pgvector halfvec binary format: int16 dimensions, int16 unused, then big-endian float16s. */
	static short[] decodeHalfvec(byte[] bytes) {
		ByteBuffer buf = ByteBuffer.wrap(bytes);
		int dims = buf.getShort();
		buf.getShort();
		short[] v = new short[dims];
		buf.asShortBuffer().get(v);
		return v;
	}

	@Override
	public Health health() {
		// UNKNOWN while loading: the API still serves (from Postgres), so overall health stays UP.
		InMemoryGraph graph = snapshot.get();
		Health.Builder h = graph == null ? Health.unknown() : Health.up();
		h.withDetail("state", state);
		if (graph != null) {
			h.withDetail("concepts", graph.nodeCount())
				.withDetail("edges", graph.edgeCount())
				.withDetail("approxMegabytes", graph.approximateBytes() / (1 << 20))
				.withDetail("loadMillis", lastLoad.toMillis());
		}
		return h.build();
	}
}
