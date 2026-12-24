"""Do passages from the full articles make better bridges than the summaries alone? (task 3.11)

  uv run --extra models python -m tangent_ml.eval_passages            estimate the cost; asks no LLM
  uv run --extra models python -m tangent_ml.eval_passages --spend 0.40   run it, spending at most about that

Writes and judges one bridge per pair both ways: 100 random pairs that have a bridge, and every pair where the
summaries gave none. Results go to evals/bridges/compare-v2-v3.jsonl; the stored bridges are not changed.
"""

import argparse
import asyncio
import json
from decimal import Decimal
from math import comb

import httpx
from psycopg_pool import AsyncConnectionPool

from .bridges import LlmUnavailable, OpenRouter, build_messages, write_bridge
from .eval_bridges import EVAL_DIR, concept, gather_limited
from .judge import Verdict, judge, judge_messages
from .linker.encoder import load_encoder
from .rag.store import PassageSearch
from .settings import Settings

PAIRS = """
(SELECT b.src_concept_id, b.dst_concept_id, s.title, s.summary, d.title, d.summary, false
 FROM bridges b JOIN concepts s ON s.id = b.src_concept_id JOIN concepts d ON d.id = b.dst_concept_id
 WHERE b.text IS NOT NULL ORDER BY md5(b.src_concept_id || '-' || b.dst_concept_id) LIMIT %s)
UNION ALL
SELECT b.src_concept_id, b.dst_concept_id, s.title, s.summary, d.title, d.summary, true
FROM bridges b JOIN concepts s ON s.id = b.src_concept_id JOIN concepts d ON d.id = b.dst_concept_id
WHERE b.text IS NULL
"""
# Dollars per input token, and per reply (mostly the judge's reasoning), from the bridges written so far.
WRITER_IN, WRITER_REPLY = 0.10e-6, 0.00002
JUDGE_IN, JUDGE_REPLY = 0.25e-6, 0.0005


class Cap:
    """Stops asking once the limit is reached; calls already under way still finish."""

    def __init__(self, usd: float):
        self.limit, self.spent = Decimal(str(usd)), Decimal(0)

    async def check(self) -> None:
        if self.spent >= self.limit:
            raise LlmUnavailable(f"The ${self.limit} for this run is spent")

    async def add(self, cost: Decimal | None) -> None:
        self.spent += Decimal("0.001") if cost is None else cost


def tokens(messages: list[dict[str, str]]) -> float:
    return sum(len(m["content"]) for m in messages) / 4.3


def estimate(pairs: list) -> float:
    total = 0.0
    for a, b in pairs:
        total += tokens(build_messages(a, b)) * WRITER_IN + WRITER_REPLY
        total += tokens(judge_messages(a, b, "x" * 200)) * JUDGE_IN + JUDGE_REPLY
    return total


def sign_test(wins: int, losses: int) -> float:
    """Two-sided chance of a split at least this uneven if neither way were better (McNemar, exact)."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n) if n else 1.0


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spend", type=float, default=0, help="most to spend, in dollars; without it, only an estimate")
    ap.add_argument("--n", type=int, default=100)
    args = ap.parse_args()
    settings = Settings()
    async with httpx.AsyncClient() as http, AsyncConnectionPool(settings.database_url, open=False) as pool:
        async with pool.connection() as conn:
            rows = await (await conn.execute(PAIRS, (args.n,))).fetchall()
        before = [(concept(r[2], r[3]), concept(r[4], r[5])) for r in rows]
        search = PassageSearch(pool, http, lambda: load_encoder(batch=32))
        after = await asyncio.gather(*(search.add_passages(r[0], a, r[1], b)
                                       for r, (a, b) in zip(rows, before, strict=True)))
        found = sum(len(a.passages) + len(b.passages) for a, b in after)
        print(f"{len(rows)} pairs, {found / len(rows):.1f} passages each; "
              f"none for {sum(not (a.passages or b.passages) for a, b in after)}")
        cost = [estimate(before), estimate(after)]
        print(f"estimate: ${cost[0]:.3f} with summaries + ${cost[1]:.3f} with passages = ${sum(cost):.2f}")
        if not args.spend:
            return

        cap = Cap(args.spend)
        llm = OpenRouter(http, settings.openrouter_api_key, settings.llm_model, settings.llm_max_concurrency, cap)

        async def one(a, b) -> tuple[str | None, Verdict | None]:
            text, _ = await write_bridge(llm, a, b)
            return text, await judge(llm, a, b, text) if text else None

        done = await gather_limited(one(*p) for pair in zip(before, after, strict=True) for p in pair)
    report(rows, after, done, cap.spent)


def report(rows: list, after: list, done: list, spent: Decimal) -> None:
    lines, errors = [], 0
    for r, (a, b), old, new in zip(rows, after, done[::2], done[1::2], strict=True):
        if isinstance(old, BaseException) or isinstance(new, BaseException):
            errors += 1  # leave the pair out of both sides
            continue
        line = {"from": r[2], "to": r[4], "had_none": r[6]}
        for label, (text, verdict) in (("summaries", old), ("passages", new)):
            line[label] = {"text": text, "passes": bool(verdict and verdict.faithful and verdict.explains_link),
                           "unsupported": verdict.unsupported_claims if verdict else None}
        lines.append({**line, "passages_given": len(a.passages) + len(b.passages)})
    with (EVAL_DIR / "compare-v2-v3.jsonl").open("w") as f:
        f.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    print(f"{len(lines)} pairs compared, {errors} left out after errors, ${spent:.3f} spent")
    for name, some in (("had a bridge", [x for x in lines if not x["had_none"]]),
                       ("had none", [x for x in lines if x["had_none"]])):
        ok = [(x["summaries"]["passes"], x["passages"]["passes"]) for x in some]
        wins, losses = sum(n and not o for o, n in ok), sum(o and not n for o, n in ok)
        print(f"  {name} ({len(ok)}): first try passes {sum(o for o, _ in ok)} -> {sum(n for _, n in ok)}; "
              f"better {wins}, worse {losses}, p = {sign_test(wins, losses):.3f}")


if __name__ == "__main__":
    asyncio.run(main())
