"""Generate trails for a fixed set of seeds and measure how they hold together.

For each seed the script asks the running API for a trail, then reads the steps' summary
embeddings from Postgres and reports, per trail:

  drift_min    lowest similarity of a step to the centroid of the steps before it
               (low = the trail wandered off its subject: Silk Road -> BlackBerry)
  echo_max     highest similarity of a step to any earlier step
               (high = the trail repeats itself: album after album)
  start_end    similarity of the first and last step (lower = more surprising destination)
  same_cat     steps with the same category as the step before (album -> album)
  media        steps with an attached video, paper or object, and how many kinds the trail mixes

These are proxies, not the acceptance test: that is the human rating of the same 50 trails
(`--ratings` writes a sheet for two raters). Run against two API configs and compare the summaries
to tune `tangent.trails.scoring`.

    uv run python eval_trails.py                       # table + summary
    uv run python eval_trails.py --save before.json    # keep the results to compare later
    uv run python eval_trails.py --ratings ratings.csv # sheet for the coherence ratings
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import os
import statistics
import sys
from dataclasses import asdict, dataclass

import httpx
import psycopg

# 50 seeds across science, history, arts, food, sport, tech and nature. Fixed so runs compare.
SEEDS = [
    "Silk Road", "Taylor Swift", "Black hole", "Byzantine Empire", "Jazz",
    "Octopus", "Mitochondria", "Ramen", "Riemann hypothesis", "Sourdough",
    "Ansel Adams", "Bloom filter", "Photosynthesis", "French Revolution", "Chess",
    "Volcano", "Coffee", "Renaissance", "Quantum entanglement", "William Shakespeare",
    "Roman Empire", "Dinosaur", "Bitcoin", "Origami", "Antarctica",
    "Ludwig van Beethoven", "Samurai", "Tea", "Plate tectonics", "Vikings",
    "Impressionism", "Machine learning", "Ancient Egypt", "Western honey bee", "Moon",
    "Mount Everest", "Olympic Games", "Basketball", "Chocolate", "Penicillin",
    "Great Wall of China", "Hip-hop", "Electric vehicle", "Coral reef", "Sushi",
    "Cryptography", "Leonardo da Vinci", "Ottoman Empire", "Tardigrade", "Jupiter",
]

# Same thresholds as application.yml, so "off topic" and "repeat" counts match what the scorer
# penalizes. Two random concepts score ~0.44, two linked ones ~0.61.
DRIFT_FLOOR = 0.70
ECHO_CEILING = 0.85


@dataclass
class TrailResult:
    seed: str
    titles: list[str]
    score: float | None
    drift_min: float | None
    echo_max: float | None
    start_end: float | None
    off_topic_steps: int
    repeat_steps: int
    same_category_steps: int = 0
    categories: list[str | None] | None = None
    error: str | None = None
    media_steps: int = 0
    media_kinds: int = 0


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def shape(vectors: list[list[float]]) -> tuple[float, float, float, int, int]:
    """drift_min, echo_max, start_end, off-topic steps and repeat steps for unit vectors in order."""
    drift_min, echo_max = 1.0, 0.0
    off_topic = repeats = 0
    for k in range(1, len(vectors)):
        earlier = vectors[:k]
        centroid = _normalize([sum(col) for col in zip(*earlier, strict=True)])
        to_centroid = _dot(vectors[k], centroid)
        closest = max(_dot(vectors[k], e) for e in earlier)
        drift_min = min(drift_min, to_centroid)
        echo_max = max(echo_max, closest)
        off_topic += to_centroid < DRIFT_FLOOR
        repeats += closest > ECHO_CEILING
    return drift_min, echo_max, _dot(vectors[0], vectors[-1]), off_topic, repeats


def same_category_steps(categories: list[str | None]) -> int:
    return sum(1 for a, b in itertools.pairwise(categories) if a is not None and a == b)


def fetch_features(conn: psycopg.Connection, ids: list[int]) -> dict[int, tuple[list[float] | None, str | None]]:
    rows = conn.execute(
        "SELECT id, embedding::vector::real[], category FROM concepts WHERE id = ANY(%s)", (ids,)
    ).fetchall()
    return {i: (_normalize(list(v)) if v is not None else None, cat) for i, v, cat in rows}


def evaluate(client: httpx.Client, conn: psycopg.Connection, seed: str, length: int) -> TrailResult:
    resp = client.post("/api/trails/generate", json={"seedTitle": seed, "length": length})
    if resp.status_code != 200:
        detail = resp.json().get("detail", resp.text) if resp.content else resp.reason_phrase
        return TrailResult(seed, [], None, None, None, None, 0, 0, error=f"{resp.status_code}: {detail}")
    body = resp.json()
    steps = body["steps"]
    feats = fetch_features(conn, [s["id"] for s in steps])
    ordered = [feats[s["id"]][0] for s in steps if feats.get(s["id"], (None,))[0] is not None]
    cats = [feats.get(s["id"], (None, None))[1] for s in steps]
    titles = [s["title"] for s in steps]
    if len(ordered) < 2:
        return TrailResult(seed, titles, body["score"], None, None, None, 0, 0, error="missing embeddings")
    d, e, se, off, rep = shape(ordered)
    media = [m for m in body.get("media") or [] if m]
    return TrailResult(seed, titles, body["score"], d, e, se, off, rep, same_category_steps(cats), cats,
                       media_steps=len(media), media_kinds=len({m["kind"] for m in media}))


def summarize(results: list[TrailResult]) -> dict[str, float]:
    ok = [r for r in results if r.error is None]
    steps = sum(len(r.titles) - 1 for r in ok) or 1
    return {
        "trails": len(ok),
        "errors": len(results) - len(ok),
        "drift_min_mean": round(statistics.mean(r.drift_min for r in ok), 3),
        "echo_max_mean": round(statistics.mean(r.echo_max for r in ok), 3),
        "start_end_mean": round(statistics.mean(r.start_end for r in ok), 3),
        "off_topic_step_rate": round(sum(r.off_topic_steps for r in ok) / steps, 3),
        "repeat_step_rate": round(sum(r.repeat_steps for r in ok) / steps, 3),
        "same_category_step_rate": round(sum(r.same_category_steps for r in ok) / steps, 3),
        "trails_with_category_run": sum(r.same_category_steps > 0 for r in ok),
        "trails_with_off_topic": sum(r.off_topic_steps > 0 for r in ok),
        "trails_with_repeat": sum(r.repeat_steps > 0 for r in ok),
        "media_step_rate": round(sum(r.media_steps for r in ok) / sum(len(r.titles) for r in ok), 3),
        "trails_with_2_media_kinds": sum(r.media_kinds >= 2 for r in ok),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default=os.environ.get("TANGENT_API", "http://localhost:8080"))
    ap.add_argument("--db", default=os.environ.get("DATABASE_URL", "postgresql://tangent:tangent@localhost:5432/tangent"))
    ap.add_argument("--length", type=int, default=7)
    ap.add_argument("--seeds", nargs="*", help="override the fixed seed list")
    ap.add_argument("--save", help="write all results and the summary as JSON")
    ap.add_argument("--ratings", help="write a CSV for two raters to mark each trail coherent (y/n)")
    ap.add_argument("--quiet", action="store_true", help="print only the summary")
    args = ap.parse_args()

    results = []
    with httpx.Client(base_url=args.api, timeout=30) as client, psycopg.connect(args.db) as conn:
        for seed in args.seeds or SEEDS:
            r = evaluate(client, conn, seed, args.length)
            results.append(r)
            if args.quiet:
                continue
            if r.error:
                print(f"!! {seed}: {r.error}")
            else:
                flags = ("D" * r.off_topic_steps) + ("E" * r.repeat_steps) + ("C" * r.same_category_steps)
                print(f"{r.drift_min:.2f} {r.echo_max:.2f} {r.start_end:.2f} {flags:<6} {' → '.join(r.titles)}")

    summary = summarize(results)
    print(json.dumps(summary, indent=2))
    if args.save:
        with open(args.save, "w") as f:
            json.dump({"summary": summary, "trails": [asdict(r) for r in results]}, f, indent=2)
    if args.ratings:
        with open(args.ratings, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["seed", "trail", "rater_1_coherent", "rater_2_coherent", "notes"])
            for r in results:
                if r.error is None:
                    w.writerow([r.seed, " → ".join(r.titles), "", "", ""])
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
