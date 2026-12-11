"""Bridge faithfulness eval (task 1.9). Run from services/ml: uv run python -m tangent_ml.eval_bridges ...

  judge        LLM-judge every bridge not judged yet (--all: re-judge everything)
  compare N    write prompt-v2 bridges for N random v1 pairs (not saved), judge both versions
  regenerate   rewrite judge-failed bridges with the current prompt; keep a rewrite only if it passes,
               else store no bridge (status none) so nothing unsupported is shown. Old texts are
               appended to evals/bridges/regenerated.jsonl.
  sheet        a blind CSV of bridges for a human to label (80 shown + 20 rewritten-away), plus a key
  agreement    compare the filled-in sheet with the judge: faithfulness %, agreement, Cohen's kappa
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import psycopg

from .bridges import PROMPT_VERSION, ConceptText, OpenRouter, wikipedia_url, write_bridge
from .judge import JUDGE_MODEL, Verdict, judge
from .settings import Settings

EVAL_DIR = Path(__file__).resolve().parents[3] / "evals" / "bridges"

ROWS = """
SELECT b.src_concept_id, b.dst_concept_id, b.text, b.prompt_version, b.faithfulness,
       s.title, s.summary, d.title, d.summary
FROM bridges b
JOIN concepts s ON s.id = b.src_concept_id
JOIN concepts d ON d.id = b.dst_concept_id
"""


def concept(title: str, summary: str) -> ConceptText:
    return ConceptText(title, summary, wikipedia_url(title))


async def gather_limited(coros, limit: int = 8):
    slots = asyncio.Semaphore(limit)

    async def run(c):
        async with slots:
            return await c

    return await asyncio.gather(*(run(c) for c in coros), return_exceptions=True)


async def save_verdict(conn, src: int, dst: int, v: Verdict) -> None:
    await conn.execute(
        "UPDATE bridges SET faithfulness = %s, judge_model = %s, judge_notes = %s::jsonb, "
        "judge_cost_usd = %s, judged_at = now() WHERE src_concept_id = %s AND dst_concept_id = %s",
        (1.0 if v.faithful else 0.0, JUDGE_MODEL, json.dumps(v.notes()), v.cost_usd, src, dst),
    )


def report(label: str, verdicts: list[Verdict | BaseException]) -> None:
    ok = [v for v in verdicts if isinstance(v, Verdict)]
    errors = len(verdicts) - len(ok)
    faithful = sum(v.faithful for v in ok)
    linked = sum(v.explains_link for v in ok)
    cost = sum((v.cost_usd or Decimal(0)) for v in ok)
    pct = 100 * faithful / len(ok) if ok else 0
    print(f"{label}: {faithful}/{len(ok)} faithful ({pct:.1f}%), {linked} explain the link, "
          f"{errors} judge errors, judge cost ${cost:.4f}")


async def cmd_judge(conn, llm, args) -> None:
    where = "WHERE b.text IS NOT NULL" + ("" if args.all else " AND b.judged_at IS NULL")
    rows = await (await conn.execute(ROWS + where)).fetchall()
    print(f"judging {len(rows)} bridges with {JUDGE_MODEL}")
    verdicts = await gather_limited(judge(llm, concept(r[5], r[6]), concept(r[7], r[8]), r[2]) for r in rows)
    for r, v in zip(rows, verdicts, strict=True):
        if isinstance(v, Verdict):
            await save_verdict(conn, r[0], r[1], v)
        else:
            print(f"  judge failed on {r[5]} -> {r[7]}: {v}", file=sys.stderr)
    await conn.commit()
    report("judged", verdicts)


async def cmd_compare(conn, llm, args) -> None:
    rows = await (await conn.execute(
        ROWS + "WHERE b.text IS NOT NULL AND b.prompt_version = 'v1' ORDER BY b.src_concept_id, b.dst_concept_id"
    )).fetchall()
    rows = random.Random(args.seed).sample(rows, min(args.n, len(rows)))
    pairs = [(concept(r[5], r[6]), concept(r[7], r[8])) for r in rows]
    written = await gather_limited(write_bridge(llm, a, b) for a, b in pairs)
    old = await gather_limited(judge(llm, a, b, r[2]) for (a, b), r in zip(pairs, rows, strict=True))
    new_jobs = [(i, a, b, w[0]) for i, ((a, b), w) in enumerate(zip(pairs, written, strict=True))
                if not isinstance(w, BaseException) and w[0]]
    new = await gather_limited(judge(llm, a, b, t) for _, a, b, t in new_jobs)
    declined = sum(1 for w in written if not isinstance(w, BaseException) and w[0] is None)
    report("v1", old)
    report(f"{PROMPT_VERSION} (of the {len(new_jobs)} it wrote; declined {declined})", new)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    out = EVAL_DIR / f"compare-v1-{PROMPT_VERSION}.jsonl"
    by_index = dict(zip((i for i, *_ in new_jobs), new, strict=True))
    with out.open("w") as f:
        for i, ((a, b), r) in enumerate(zip(pairs, rows, strict=True)):
            w, o, n = written[i], old[i], by_index.get(i)
            f.write(json.dumps({
                "from": a.title, "to": b.title,
                "v1": r[2], "v1_faithful": getattr(o, "faithful", None), "v1_unsupported": getattr(o, "unsupported_claims", None),
                PROMPT_VERSION: None if isinstance(w, BaseException) else w[0],
                f"{PROMPT_VERSION}_faithful": getattr(n, "faithful", None),
                f"{PROMPT_VERSION}_unsupported": getattr(n, "unsupported_claims", None),
            }) + "\n")
    print(f"wrote {out.relative_to(EVAL_DIR.parents[1])}")


async def cmd_regenerate(conn, llm, args) -> None:
    rows = await (await conn.execute(ROWS + "WHERE b.text IS NOT NULL AND b.faithfulness = 0")).fetchall()
    print(f"rewriting {len(rows)} judge-failed bridges with prompt {PROMPT_VERSION}")

    async def one(r):
        a, b = concept(r[5], r[6]), concept(r[7], r[8])
        tries = []
        for _ in range(args.attempts):
            text, completion = await write_bridge(llm, a, b)
            if text is None:
                return text, completion, None, tries
            v = await judge(llm, a, b, text)
            tries.append({"text": text, "unsupported": v.unsupported_claims})
            if v.faithful:
                return text, completion, v, tries
        return None, completion, None, tries

    results = await gather_limited(one(r) for r in rows)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    kept = dropped = declined = errors = 0
    with (EVAL_DIR / "regenerated.jsonl").open("a") as log:
        for r, res in zip(rows, results, strict=True):
            if isinstance(res, BaseException):
                errors += 1
                print(f"  failed on {r[5]} -> {r[7]}: {res}", file=sys.stderr)
                continue
            text, completion, verdict, tries = res
            notes = await (await conn.execute(
                "SELECT judge_notes FROM bridges WHERE src_concept_id = %s AND dst_concept_id = %s", (r[0], r[1])
            )).fetchone()
            log.write(json.dumps({"from": r[5], "to": r[7], "old": r[2], "old_version": r[3],
                                  "old_unsupported": (notes[0] or {}).get("unsupported_claims"),
                                  "new": text, "attempts": tries}) + "\n")
            await conn.execute(
                "UPDATE bridges SET text = %s, prompt_version = %s, prompt_tokens = %s, completion_tokens = %s, "
                "cost_usd = coalesce(cost_usd, 0) + coalesce(%s, 0), latency_ms = %s "
                "WHERE src_concept_id = %s AND dst_concept_id = %s",
                (text, PROMPT_VERSION, completion.prompt_tokens, completion.completion_tokens,
                 completion.cost_usd, completion.latency_ms, r[0], r[1]),
            )
            if verdict:
                await save_verdict(conn, r[0], r[1], verdict)
                kept += 1
            else:
                await conn.execute(
                    "UPDATE bridges SET faithfulness = NULL, judged_at = NULL "
                    "WHERE src_concept_id = %s AND dst_concept_id = %s", (r[0], r[1]))
                if tries:
                    dropped += 1
                else:
                    declined += 1
    await conn.commit()
    print(f"rewritten and passing: {kept}; model declined (NO_CONNECTION): {declined}; "
          f"still failing after {args.attempts} tries, hidden: {dropped}; errors: {errors}")


async def cmd_sheet(conn, _llm, args) -> None:
    rng = random.Random(args.seed)
    shown = await (await conn.execute(
        ROWS + "WHERE b.text IS NOT NULL AND b.judged_at IS NOT NULL ORDER BY b.src_concept_id, b.dst_concept_id"
    )).fetchall()
    shown = rng.sample(shown, min(80, len(shown)))
    items = [{"from": r[5], "to": r[7], "a": r[6], "b": r[8], "bridge": r[2], "set": "shown",
              "judge_faithful": r[4] == 1.0} for r in shown]
    regen = EVAL_DIR / "regenerated.jsonl"
    if regen.exists():
        old = [json.loads(line) for line in regen.read_text().splitlines()]
        summaries = dict(await (await conn.execute(
            "SELECT title, summary FROM concepts WHERE title = ANY(%s)",
            ([o["from"] for o in old] + [o["to"] for o in old],))).fetchall())
        for o in rng.sample(old, min(20, len(old))):
            items.append({"from": o["from"], "to": o["to"], "a": summaries[o["from"]], "b": summaries[o["to"]],
                          "bridge": o["old"], "set": "rewritten-away", "judge_faithful": False})
    rng.shuffle(items)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    with (EVAL_DIR / "labels-1.9.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "from", "to", "bridge", "faithful (y/n)", "notes", "passage_from", "passage_to"])
        for i, it in enumerate(items, 1):
            w.writerow([i, it["from"], it["to"], it["bridge"], "", "", it["a"], it["b"]])
    with (EVAL_DIR / "labels-1.9.key.json").open("w") as f:
        json.dump([{"id": i, "from": it["from"], "to": it["to"], "set": it["set"],
                    "judge_faithful": it["judge_faithful"]} for i, it in enumerate(items, 1)], f, indent=1)
    print(f"wrote {len(items)} rows to evals/bridges/labels-1.9.csv (judge verdicts kept apart in the .key.json)")


def kappa(pairs: list[tuple[bool, bool]]) -> float:
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def cmd_agreement(args) -> None:
    key = {k["id"]: k for k in json.loads((EVAL_DIR / "labels-1.9.key.json").read_text())}
    labels = {}
    with open(args.labels, newline="") as f:
        for row in csv.DictReader(f):
            v = row["faithful (y/n)"].strip().lower()[:1]
            if v in ("y", "n"):
                labels[int(row["id"])] = v == "y"
    pairs = [(labels[i], key[i]["judge_faithful"]) for i in sorted(labels)]
    shown = [labels[i] for i in labels if key[i]["set"] == "shown"]
    print(f"labeled {len(labels)}/{len(key)}")
    print(f"human: shown bridges faithful {sum(shown)}/{len(shown)} ({100 * sum(shown) / max(len(shown), 1):.1f}%)")
    agree = sum(h == j for h, j in pairs)
    tp = sum(1 for h, j in pairs if not h and not j)
    print(f"judge agrees with human on {agree}/{len(pairs)} ({100 * agree / len(pairs):.1f}%), kappa {kappa(pairs):.2f}")
    print(f"unfaithful caught by judge: {tp}/{sum(not h for h, _ in pairs)}; "
          f"judge flags a human called faithful: {sum(1 for h, j in pairs if h and not j)}")
    for i in sorted(labels):
        if labels[i] != key[i]["judge_faithful"]:
            print(f"  #{i} {key[i]['from']} -> {key[i]['to']}: human {'y' if labels[i] else 'n'}, "
                  f"judge {'y' if key[i]['judge_faithful'] else 'n'}")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("judge").add_argument("--all", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("n", type=int)
    c.add_argument("--seed", type=int, default=19)
    sub.add_parser("regenerate").add_argument("--attempts", type=int, default=2)
    sub.add_parser("sheet").add_argument("--seed", type=int, default=19)
    sub.add_parser("agreement").add_argument("labels")
    args = ap.parse_args()
    if args.cmd == "agreement":
        return cmd_agreement(args)
    settings = Settings()
    async with httpx.AsyncClient() as client, await psycopg.AsyncConnection.connect(settings.database_url) as conn:
        llm = OpenRouter(client, settings.openrouter_api_key, settings.llm_model, settings.llm_max_concurrency)
        await {"judge": cmd_judge, "compare": cmd_compare, "regenerate": cmd_regenerate,
               "sheet": cmd_sheet}[args.cmd](conn, llm, args)


if __name__ == "__main__":
    asyncio.run(main())
