package dev.tangent.api.config;

import java.util.Arrays;
import java.util.List;

import dev.tangent.api.trail.TrailScoring;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tangent")
public record TangentProperties(String mlBaseUrl, String supabaseUrl, Topics topics, Trails trails, Limits limits) {

	/** What one address may ask for; see RateLimitFilter. Off for `make api`, or load tests would hit it. */
	public record Limits(boolean enabled, int requestsPerMinute, int trailsPerMinute) {
	}

	/**
	 * @param mediaContent comma-separated topics of non-Wikipedia sources (papers, museum objects,
	 *        videos) that ContentLoader stores in content_items
	 * @param contentLinked the entity linker's output, which ContentLinkLoader stores in content_concepts
	 */
	public record Topics(String userEvents, String wikipediaContent, String mediaContent, String contentLinked) {

		public List<String> mediaContentTopics() {
			return mediaContent == null || mediaContent.isBlank() ? List.of()
					: Arrays.stream(mediaContent.split(",")).map(String::trim).filter(t -> !t.isEmpty()).toList();
		}
	}

	/**
	 * @param inMemory serve trails from an in-memory snapshot of the graph (default true); Postgres
	 *        serves them while it loads, and always when this is false
	 * @param noveltyWeight cost of a step the signed-in person surely knows, in nats of click
	 *        probability; scaled down for ones they may know. 0 gives everyone the same trails
	 * @param similarNeighbors topics close in meaning looked up around each one a person knows, to suggest what's
	 *        next; 0 follows only the graph's links
	 * @param nightlyPool make the start screen's trails every night (default true)
	 */
	public record Trails(int beamWidth, int maxNeighbors, TrailScoring scoring, Boolean inMemory, double noveltyWeight,
			int similarNeighbors, Boolean nightlyPool, Media media) {

		public Trails {
			if (scoring == null) {
				scoring = TrailScoring.NONE;
			}
			if (inMemory == null) {
				inMemory = true;
			}
			if (nightlyPool == null) {
				nightlyPool = true;
			}
			if (media == null) {
				media = Media.DEFAULT;
			}
		}
	}

	/**
	 * Videos, papers and museum objects attached to trail steps.
	 *
	 * @param minKinds media kinds a trail should mix; a lower-scoring trail from the same search is
	 *        taken to get them, if it scores within {@code maxScoreLoss} of the best
	 * @param perKind candidates fetched per step and kind
	 * @param minConfidence links below this aren't shown: in the 2.6 eval, 85% of them were right
	 *        against 99% of those at 0.6 or more
	 * @param kindBonus the trail search's reward for a step that adds a kind the trail lacks, in nats
	 *        of click probability; 0 picks trails without looking at media
	 */
	public record Media(int minKinds, double maxScoreLoss, int perKind, double minConfidence, double kindBonus) {

		public static final Media DEFAULT = new Media(2, 1.0, 3, 0.6, 0);
	}
}
