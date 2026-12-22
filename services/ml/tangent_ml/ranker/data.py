"""Lists of trails people saw, and what they did with each."""

from collections import defaultdict
from dataclasses import dataclass

import psycopg

IGNORED, OPENED, FINISHED, SAVED = 0, 1, 2, 3  # saved: at least one of its cards


@dataclass(frozen=True)
class Shown:
    """The trails one reader saw in one list, in the order shown."""

    reader: str
    features: list[dict[str, float]]
    labels: list[int]


# A trail counts as shown if the reader got that far down the list. Finishing and saving count for the
# list the trail was opened from, for a day. Text ids and the pattern: props come from the app unchecked.
QUERY = """
WITH views AS (
    SELECT user_id AS reader, props->>'feedId' AS feed, max(least((props->>'seen')::int, 100)) AS seen
    FROM interaction_events
    WHERE type = 'feed_view' AND user_id IS NOT NULL AND props->>'seen' ~ '^[0-9]{1,4}$'
    GROUP BY 1, 2
), opens AS (
    SELECT user_id AS reader, props->>'feedId' AS feed, trail_id, min(occurred_at) AS at
    FROM interaction_events WHERE type = 'feed_open' AND trail_id IS NOT NULL
    GROUP BY 1, 2, 3
)
SELECT v.reader::text, v.feed, i.item->'features',
       CASE WHEN o.at IS NULL THEN 0 ELSE coalesce((
           SELECT max(CASE e.type WHEN 'save' THEN 3 WHEN 'trail_complete' THEN 2 END)
           FROM interaction_events e
           WHERE e.user_id = v.reader AND e.trail_id = o.trail_id AND e.type IN ('save', 'trail_complete')
             AND e.occurred_at BETWEEN o.at AND o.at + interval '1 day'), 1) END AS label
FROM views v
JOIN feed_lists f ON f.id::text = v.feed AND (f.user_id IS NULL OR f.user_id = v.reader)
CROSS JOIN LATERAL jsonb_array_elements(f.items) WITH ORDINALITY AS i(item, position)
LEFT JOIN opens o ON o.reader = v.reader AND o.feed = v.feed AND o.trail_id::text = i.item->>'trailId'
WHERE i.position <= v.seen
ORDER BY f.made_at, v.feed, v.reader, i.position
"""


def load(conn: psycopg.Connection) -> list[Shown]:
    lists: dict[tuple[str, str], tuple[list, list]] = defaultdict(lambda: ([], []))
    for reader, feed, features, label in conn.execute(QUERY):
        rows, labels = lists[reader, feed]
        rows.append(features)
        labels.append(label)
    return [Shown(reader, rows, labels) for (reader, _), (rows, labels) in lists.items()]


def usable(lists: list[Shown]) -> list[Shown]:
    """Lists that can teach an order: something in them was wanted more than something else."""
    return [s for s in lists if len(set(s.labels)) > 1]
