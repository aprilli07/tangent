package dev.tangent.api.knowledge;

import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

import dev.tangent.api.concept.Concept;
import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.concept.GraphSnapshotLoader;
import dev.tangent.api.config.TangentProperties;
import dev.tangent.api.feed.Feed;
import dev.tangent.api.feed.FeedService;
import dev.tangent.api.trail.TrailFinder;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

/**
 * Prints what the model makes of each account, to judge by eye: {@code make knowledge}. Changes nothing
 * they know; their feed is made if it is out of date, as when they open the app.
 * For each known concept it also shows the trail from there with and without the novelty cost.
 */
@Component
@ConditionalOnProperty(name = "tangent.knowledge.report", havingValue = "true")
class KnowledgeReport implements ApplicationRunner {

	private final JdbcTemplate jdbc;
	private final KnowledgeRepository knowledge;
	private final KnowledgeService service;
	private final FeedService feed;
	private final ObjectMapper json;
	private final ConceptRepository concepts;
	private final GraphSnapshotLoader snapshots;
	private final TangentProperties.Trails settings;
	private final ConfigurableApplicationContext app;

	KnowledgeReport(JdbcTemplate jdbc, KnowledgeRepository knowledge, KnowledgeService service, FeedService feed, ObjectMapper json,
			ConceptRepository concepts,
			GraphSnapshotLoader snapshots, TangentProperties props, ConfigurableApplicationContext app) {
		this.jdbc = jdbc;
		this.knowledge = knowledge;
		this.service = service;
		this.feed = feed;
		this.json = json;
		this.concepts = concepts;
		this.snapshots = snapshots;
		this.settings = props.trails();
		this.app = app;
	}

	@Override
	public void run(ApplicationArguments args) {
		var graph = snapshots.reload();
		var finder = new TrailFinder(graph, graph, settings.scoring(), settings.beamWidth(), settings.maxNeighbors());
		for (UUID user : jdbc.queryForList("SELECT id FROM users ORDER BY created_at", UUID.class)) {
			Map<Long, Double> direct = knowledge.direct(user);
			System.out.println("\n=== account " + user.toString().substring(0, 8) + ": " + direct.size() + " concepts seen");
			print("directly", direct, 40);
			var estimates = KnowledgeModel.spread(direct, graph, graph);
			var spread = new java.util.HashMap<>(estimates);
			spread.keySet().removeAll(direct.keySet());
			print("most likely known, from neighbours (" + spread.size() + " estimated)", spread, 12);
			long asking = System.nanoTime();
			var next = service.frontier(user, 100);
			System.out.printf("-- frontier (%.0f ms)%n", (System.nanoTime() - asking) / 1e6);
			for (boolean byMeaning : new boolean[] { false, true }) {
				System.out.println(byMeaning ? "   only similar:" : "   linked:");
				next.stream().filter(s -> s.byMeaning() == byMeaning).limit(12).forEach(s -> System.out.printf(
						"  %.2f  %s  (you know %s)%n", s.pKnown(), s.concept().title(), s.because()));
			}

			long asked = System.nanoTime();
			var trails = json.readValue(feed.personal(user), Feed.class).trails();
			double first = (System.nanoTime() - asked) / 1e6;
			double[] again = java.util.stream.IntStream.range(0, 200).mapToDouble(i -> {
				long t = System.nanoTime();
				feed.personal(user);
				return (System.nanoTime() - t) / 1e6;
			}).sorted().toArray();
			System.out.printf("-- start screen (first %.0f ms, then %.1f ms, p95 %.1f ms)%n", first, again[100], again[190]);
			trails.forEach(c -> System.out.printf("  [%s]  %s > %s%n", c.reason(), c.title(), String.join(" > ", c.stops())));

			long start = System.nanoTime();
			var familiar = service.familiarity(user);
			System.out.printf("-- trails without > with novelty (familiarity took %.1f ms)%n", (System.nanoTime() - start) / 1e6);
			direct.entrySet().stream().filter(e -> e.getValue() > 0.5).map(Map.Entry::getKey).sorted().limit(12).forEach(id -> {
				var plain = finder.find(id, 6, Map.of(), 0);
				var fresh = finder.find(id, 6, familiar, settings.noveltyWeight());
				if (!plain.isEmpty() && !fresh.isEmpty()) {
					line(plain.getFirst().path(), familiar);
					line(fresh.getFirst().path(), familiar);
					System.out.println();
				}
			});
		}
		app.close();
	}

	private void line(List<Long> path, Map<Long, Double> familiar) {
		double already = path.stream().skip(1).mapToDouble(id -> familiar.getOrDefault(id, 0.0)).average().orElse(0);
		System.out.printf("  %.2f known  %s%n", already,
				concepts.findAllById(path).stream().map(Concept::title).collect(Collectors.joining(" > ")));
	}

	private void print(String title, Map<Long, Double> p, int limit) {
		System.out.println("-- " + title);
		var top = p.entrySet().stream().sorted(Map.Entry.<Long, Double>comparingByValue(Comparator.reverseOrder())).limit(limit).toList();
		var names = concepts.findAllById(List.copyOf(new HashSet<>(top.stream().map(Map.Entry::getKey).toList())))
			.stream()
			.collect(Collectors.toMap(Concept::id, Concept::title));
		top.forEach(e -> System.out.printf("  %.2f  %s%n", e.getValue(), names.get(e.getKey())));
	}
}
