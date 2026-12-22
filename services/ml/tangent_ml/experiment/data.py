"""What each reader did with the trails they were offered during an experiment."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

import psycopg


@dataclass
class Reader:
    first: datetime | None = None  # when they first saw a list of this experiment
    arm: str | None = None  # None if interleaved
    opened: Counter = field(default_factory=Counter)  # trails, by the order that picked them; "all" for every one
    finished: Counter = field(default_factory=Counter)
    lists: int = 0
    without_ranker: int = 0  # lists that should have used the ranker, but it couldn't be asked


# A reader takes part from the first list they saw or opened something from, for `days`. Opening counts too:
# a quick tap leaves the start screen before it reports what was seen. Finishing counts for a day after
# opening. Nothing later counts, so a reader's result never changes once their days are over.
QUERY = """
WITH touched AS (
    SELECT f.id, f.user_id AS reader, f.arm, f.ranker_id, f.items, min(e.occurred_at) AS at
    FROM feed_lists f
    JOIN interaction_events e ON e.props->>'feedId' = f.id::text AND e.user_id = f.user_id
    WHERE f.experiment_id = %(id)s AND e.type IN ('feed_view', 'feed_open')
    GROUP BY f.id
), lists AS (
    SELECT *, min(at) OVER (PARTITION BY reader) AS first FROM touched
), opens AS (
    SELECT l.id, e.trail_id, min(e.occurred_at) AS at
    FROM lists l
    JOIN interaction_events e ON e.props->>'feedId' = l.id::text AND e.user_id = l.reader
    WHERE e.type = 'feed_open' AND e.occurred_at < l.first + %(days)s * interval '1 day'
    GROUP BY 1, 2
)
SELECT l.reader::text, l.first, l.arm, l.id::text, l.ranker_id IS NULL, i.item->>'pick', i.item IS NOT NULL,
       EXISTS (SELECT 1 FROM interaction_events e
               WHERE e.user_id = l.reader AND e.trail_id = o.trail_id AND e.type = 'trail_complete'
                 AND e.occurred_at BETWEEN o.at AND o.at + interval '1 day')
FROM lists l
LEFT JOIN opens o ON o.id = l.id
LEFT JOIN LATERAL (SELECT item FROM jsonb_array_elements(l.items) AS item
                   WHERE item->>'trailId' = o.trail_id::text LIMIT 1) i ON true
WHERE l.at < l.first + %(days)s * interval '1 day'
ORDER BY l.first, l.reader, l.id
"""


def load(conn: psycopg.Connection, experiment: int, days: int, ranker: bool) -> list[Reader]:
    """In the order they joined.

    @param ranker whether the experiment has one; without it no list can be missing it
    """
    readers: dict[str, Reader] = {}
    seen = set()
    for who, first, arm, feed, by_hand, pick, opened, finished in conn.execute(QUERY, {"id": experiment, "days": days}):
        r = readers.setdefault(who, Reader(first, arm))
        if feed not in seen:
            seen.add(feed)
            r.lists += 1
            r.without_ranker += ranker and by_hand and arm != "a"
        if opened:
            for by in ("all", pick) if pick else ("all",):
                r.opened[by] += 1
                r.finished[by] += finished
    return list(readers.values())
