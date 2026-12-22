package dev.tangent.api.trail;

import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import dev.tangent.api.concept.ConceptRepository;
import dev.tangent.api.concept.GraphSnapshotLoader;
import dev.tangent.api.config.TangentProperties;
import dev.tangent.api.media.Attachment;
import dev.tangent.api.media.MediaIndex;
import dev.tangent.api.media.MediaPicker;
import dev.tangent.api.media.MediaRepository;
import org.springframework.stereotype.Component;

/** Finds the trail to show from a seed, with an item attached to each step that has one. Saves nothing. */
@Component
public class TrailBuilder {

	private final ConceptRepository concepts;
	private final GraphSnapshotLoader snapshots;
	private final TangentProperties.Trails settings;
	private final MediaRepository media;
	private final MediaIndex mediaIndex;

	public TrailBuilder(ConceptRepository concepts, GraphSnapshotLoader snapshots, TangentProperties props,
			MediaRepository media, MediaIndex mediaIndex) {
		this.concepts = concepts;
		this.snapshots = snapshots;
		this.settings = props.trails();
		this.media = media;
		this.mediaIndex = mediaIndex;
	}

	/** @param media one per step, or null where there is none */
	public record Built(List<Long> path, double score, TrailFinder.Breakdown breakdown, List<Attachment> media) {
	}

	/** The in-memory snapshot when it's loaded, otherwise Postgres; both give identical trails. */
	private TrailFinder finder() {
		var m = settings.media();
		return snapshots.current()
			.map(g -> new TrailFinder(g, g, settings.scoring(), settings.beamWidth(), settings.maxNeighbors()))
			.orElseGet(() -> new TrailFinder(concepts, concepts, settings.scoring(), settings.beamWidth(),
					settings.maxNeighbors()))
			.withMedia(m.kindBonus() > 0 ? mediaIndex.fresh() : MediaKinds.NONE, m.kindBonus(), m.minKinds());
	}

	/**
	 * Scored on clicks and summary embeddings ({@link TrailFinder}). Of the search's best trails, the
	 * top one is taken unless it mixes fewer than {@code media.minKinds} kinds of media and another,
	 * scoring within {@code media.maxScoreLoss} of it, does.
	 *
	 * @param familiar how familiar concepts are to the reader, 0 to 1; those steps cost extra
	 * @return empty if the seed doesn't lead far enough
	 */
	public Optional<Built> build(long seed, int length, Map<Long, Double> familiar) {
		var best = finder().find(seed, length, familiar, settings.noveltyWeight());
		if (best.isEmpty()) {
			return Optional.empty();
		}
		var ids = new LinkedHashSet<Long>();
		best.forEach(t -> ids.addAll(t.path()));
		var m = settings.media();
		List<Attachment> candidates = media.candidates(ids, m.perKind(), m.minConfidence());
		var top = best.getFirst();
		var chosen = top;
		var picked = MediaPicker.pick(top.path(), candidates, m.minKinds());
		if (picked.kinds() < m.minKinds()) {
			for (var other : best) {
				if (top.score() - other.score() > m.maxScoreLoss()) {
					break;
				}
				var p = MediaPicker.pick(other.path(), candidates, m.minKinds());
				if (p.kinds() >= m.minKinds()) {
					chosen = other;
					picked = p;
					break;
				}
			}
		}
		return Optional.of(new Built(chosen.path(), chosen.score(), chosen.breakdown(), picked.media()));
	}

	/** Embeddings, from wherever trails are searched. */
	public ConceptFeatures features() {
		return snapshots.current().<ConceptFeatures>map(g -> g).orElse(concepts);
	}

	/** The media for a trail whose steps are already decided. */
	public List<Attachment> mediaFor(List<Long> path) {
		var m = settings.media();
		return MediaPicker.pick(path, media.candidates(path, m.perKind(), m.minConfidence()), m.minKinds()).media();
	}
}
