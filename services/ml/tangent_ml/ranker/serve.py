"""Scores trails with a stored ranker."""

import lightgbm as lgb
from psycopg_pool import AsyncConnectionPool

from .model import matrix


class UnknownRanker(Exception):
    pass


class RankerStore:
    """Keeps the last ranker asked for in memory. A stored ranker never changes, so it can't go stale."""

    def __init__(self, pool: AsyncConnectionPool):
        self._pool = pool
        self._loaded: tuple[int, lgb.Booster, list[str]] | None = None

    async def _fetch(self, model_id: int) -> tuple[str, list[str]] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute("SELECT model, features FROM ranker_models WHERE id = %s", (model_id,))
            return await cur.fetchone()

    async def score(self, model_id: int, rows: list[dict[str, float]]) -> list[float]:
        loaded = self._loaded
        if loaded is None or loaded[0] != model_id:
            found = await self._fetch(model_id)
            if found is None:
                raise UnknownRanker(f"No ranker {model_id}")
            loaded = self._loaded = (model_id, lgb.Booster(model_str=found[0]), found[1])
        _, booster, names = loaded
        return booster.predict(matrix(rows, names), num_threads=1).tolist()
