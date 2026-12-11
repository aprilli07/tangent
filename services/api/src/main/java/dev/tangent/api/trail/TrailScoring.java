package dev.tangent.api.trail;

/**
 * Weights for the embedding terms of a trail's score. All similarities are cosine similarities of
 * bge-small summary embeddings, where two random concepts score about 0.44 and two linked ones about
 * 0.61 (median over the top 30 links of 1,500 random concepts), so the thresholds sit well above 0.5.
 *
 * <p>The penalties are in the same unit as the edge term (nats of click probability): a step that
 * falls 0.1 below {@code driftFloor} costs {@code 0.1 * driftWeight}, as much as taking a link
 * that many times less likely.
 *
 * @param driftWeight cost per unit a step's similarity to the trail so far falls below the floor
 * @param driftFloor similarity to the centroid of the earlier steps a step should keep (anti-drift)
 * @param seedAnchor share of that centroid held by the first step, whatever the trail's length. 0 is
 *        a plain mean, which drifts along with a trail that climbs one level of generality at a time
 *        (Jazz → Music → Sound → Phenomenon → Physics); 0.5 keeps every step answerable to the seed
 * @param echoWeight cost per unit a step's similarity to its closest earlier step exceeds the ceiling
 * @param echoCeiling above this, a step nearly repeats an earlier one (Penis → Human penis)
 * @param categoryWeight cost when a step has the same category as the one before it, times the length
 *        of the run: a second album costs this much, a third twice as much (anti-echo). Embeddings
 *        can't see this: two Taylor Swift albums are only ~0.77 similar, less than Quasar and Active
 *        galactic nucleus
 * @param surpriseWeight bonus per unit of distance (1 - similarity) between the first and last step
 */
public record TrailScoring(double driftWeight, double driftFloor, double seedAnchor, double echoWeight,
		double echoCeiling, double categoryWeight, double surpriseWeight) {

	/** Edge weights only: the phase-0 behaviour. */
	public static final TrailScoring NONE = new TrailScoring(0, 0, 0, 0, 1, 0, 0);

	public TrailScoring {
		if (driftWeight < 0 || echoWeight < 0 || categoryWeight < 0 || surpriseWeight < 0) {
			throw new IllegalArgumentException("Scoring weights must not be negative");
		}
		if (seedAnchor < 0 || seedAnchor > 1) {
			throw new IllegalArgumentException("seedAnchor is a share between 0 and 1");
		}
	}
}
