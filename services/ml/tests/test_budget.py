import asyncio
from decimal import Decimal

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from tangent_ml.bridges import LlmUnavailable
from tangent_ml.budget import UNKNOWN, DailyBudget


def test_the_day_ends_at_the_limit_and_a_new_one_starts_at_zero(db):
    url = psycopg.conninfo.make_conninfo(db.info.dsn, password=db.info.password)

    async def scenario():
        async with AsyncConnectionPool(url, open=False) as pool:
            budget = DailyBudget(pool, 0.10)
            await budget.check()
            await asyncio.gather(*(budget.add(Decimal("0.009")) for _ in range(10)))  # none is lost
            await budget.add(None)
            await budget.check()
            await budget.add(Decimal("0.009"))
            with pytest.raises(LlmUnavailable, match="0.1"):
                await DailyBudget(pool, 0.10).check()  # a restart remembers
            db.execute("UPDATE llm_spend SET day = day - 1")
            await budget.check()

    asyncio.run(scenario())
    assert db.execute("SELECT cost_usd, calls FROM llm_spend").fetchall() == [(Decimal("0.099") + UNKNOWN, 12)]
