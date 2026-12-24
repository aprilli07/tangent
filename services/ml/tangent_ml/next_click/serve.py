"""Orders topics by how likely readers are to go on to them, with the ranker in model.txt."""

from pathlib import Path

import lightgbm as lgb
import numpy as np
from psycopg_pool import AsyncConnectionPool

from .features import NAMES, Topic, rows

# Popularity is `in_direct_30d`, the same count the ranker was trained on (data.read_month).
QUERY = """
WITH asked AS (SELECT * FROM unnest(%s::bigint[], %s::bigint[]) AS a(src, dst))
SELECT a.src, a.dst, s.title, coalesce(s.summary, ''), s.category, coalesce(s.in_direct_30d, 0),
       d.title, coalesce(d.summary, ''), d.category, coalesce(d.in_direct_30d, 0),
       1 - (s.embedding <=> d.embedding),
       (SELECT count(*) FROM concept_relations r WHERE r.src_id = a.src AND r.dst_id = a.dst),
       (SELECT count(*) FROM concept_relations r WHERE r.src_id = a.dst AND r.dst_id = a.src)
FROM asked a JOIN concepts s ON s.id = a.src JOIN concepts d ON d.id = a.dst
WHERE s.embedding IS NOT NULL AND d.embedding IS NOT NULL
"""


class NextClick:
    def __init__(self, pool: AsyncConnectionPool):
        self._pool = pool
        self._model = lgb.Booster(model_file=Path(__file__).with_name("model.txt"))
        if self._model.feature_name() != NAMES:
            raise RuntimeError("model.txt was trained on other features: run `make next-click` again")

    async def order(self, lists: dict[int, list[int]]) -> dict[int, list[int]]:
        """Each source's candidates, likeliest first. Ones without a summary embedding are left out."""
        pairs = [(s, c) for s, cs in lists.items() for c in cs]
        async with self._pool.connection() as conn:
            cur = await conn.execute(QUERY, ([s for s, _ in pairs], [c for _, c in pairs]))
            found = await cur.fetchall()
        return self.rank(found)

    def rank(self, found: list[tuple]) -> dict[int, list[int]]:
        sources: dict[int, Topic] = {}
        by_source: dict[int, list] = {}
        for src, dst, *s, title, summary, category, direct, similarity, to, back in found:
            sources.setdefault(src, Topic(*s))
            by_source.setdefault(src, []).append((dst, (Topic(title, summary, category, direct), similarity, to, back)))
        if not by_source:
            return {}
        x = [row for src, cs in by_source.items() for row in rows(sources[src], [c for _, c in cs])]
        scores = iter(self._model.predict(np.array(x, dtype=np.float32), num_threads=1).tolist())
        out = {}
        for src, cs in by_source.items():
            scored = [(next(scores), dst) for dst, _ in cs]
            out[src] = [dst for _, dst in sorted(scored, key=lambda p: (-p[0], p[1]))]
        return out
