"""A daily cap on LLM spending. Anyone can make a trail, and each new one costs money.

Kept in Postgres, so a restart doesn't reset it. If it can't be read, nothing is spent. Calls already under
way when the cap is reached finish, so a day can end slightly over it; the key's own limit is the hard stop.
"""

from decimal import Decimal

from psycopg_pool import AsyncConnectionPool

from .bridges import LlmUnavailable

UNKNOWN = Decimal("0.001")  # counted when OpenRouter doesn't say: more than a usual call


class DailyBudget:
    def __init__(self, pool: AsyncConnectionPool, usd_per_day: float):
        self.pool = pool
        self.limit = Decimal(str(usd_per_day))

    async def check(self) -> None:
        async with self.pool.connection() as conn:
            row = await (await conn.execute(
                "SELECT cost_usd FROM llm_spend WHERE day = (now() AT TIME ZONE 'utc')::date")).fetchone()
        if (row[0] if row else Decimal(0)) >= self.limit:
            raise LlmUnavailable(f"Today's LLM budget (${self.limit}) is spent")

    async def add(self, cost: Decimal | None) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO llm_spend VALUES ((now() AT TIME ZONE 'utc')::date, %s, 1) ON CONFLICT (day) DO UPDATE "
                "SET cost_usd = llm_spend.cost_usd + excluded.cost_usd, calls = llm_spend.calls + 1",
                (UNKNOWN if cost is None else cost,))
