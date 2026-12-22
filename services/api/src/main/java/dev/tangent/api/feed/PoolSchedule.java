package dev.tangent.api.feed;

import dev.tangent.api.concept.GraphSnapshotLoader;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

/**
 * Makes each day's trail pool. Checking every minute whether today's exists, instead of a fixed time,
 * means a laptop asleep at 3 in the morning catches up when it wakes.
 */
@Configuration
@EnableScheduling
@ConditionalOnProperty(name = "tangent.trails.nightly-pool", havingValue = "true", matchIfMissing = true)
class PoolSchedule {

	private final TrailPool pool;
	private final GraphSnapshotLoader snapshots;

	PoolSchedule(TrailPool pool, GraphSnapshotLoader snapshots) {
		this.pool = pool;
		this.snapshots = snapshots;
	}

	@Scheduled(initialDelayString = "PT5S", fixedDelayString = "PT1M")
	void daily() {
		// Without the in-memory graph this would be thousands of queries: wait for it.
		if (snapshots.current().isPresent() && !pool.isCurrent()) {
			pool.rebuild();
		}
	}
}
