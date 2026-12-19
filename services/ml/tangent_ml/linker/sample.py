"""Link a random sample of stored items and print the decisions, to read and tune thresholds.

    uv run --extra models python -m tangent_ml.linker.sample [--source youtube] [-n 30]
"""

import argparse
import json
import time

import psycopg

from ..settings import settings
from . import branding as branding_mod
from . import index as index_mod
from .encoder import load_encoder
from .link import decide, item_from_node


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--source")
    p.add_argument("-n", type=int, default=30)
    p.add_argument("--seed", type=float, default=0.42)
    p.add_argument("--json", action="store_true", help="one JSON line per item instead of text")
    args = p.parse_args()
    t = time.monotonic()
    with psycopg.connect(settings.database_url) as conn:
        index = index_mod.load(conn)
        branding = branding_mod.load(conn, index)
        conn.execute("SELECT setseed(%s)", (args.seed,))
        rows = conn.execute(
            "SELECT raw FROM content_items WHERE source <> 'wikipedia' AND (%(s)s::text IS NULL OR source = %(s)s)"
            " ORDER BY random() LIMIT %(n)s", {"s": args.source, "n": args.n}).fetchall()
    print(f"# index: {len(index.ids):,} concepts, {len(index.by_name):,} names, {time.monotonic() - t:.0f} s")
    encode = load_encoder()
    items = [item_from_node(r[0]) for r in rows]
    for item in items:
        item.branding = branding.get(item.publisher, set())
    vectors = encode([i.embedding_text() for i in items])
    for item, v in zip(items, vectors):
        d = decide(item, v, index)
        if args.json:
            print(json.dumps({"source": item.source, "title": item.title, "description": item.description,
                              "links": [vars(link) for link in d.links],
                              "ambiguous": [vars(link) for link in d.ambiguous]}))
            continue
        print(f"\n[{item.source}] {item.title[:100]}  — {(item.description or '')[:70]}")
        for link in d.links:
            print(f"   ✓ {link.title:<40} {link.method:<10} sim {link.similarity:.3f}")
        for link in d.ambiguous:
            print(f"   ? {link.title:<40} {link.method:<10} sim {link.similarity:.3f}")


if __name__ == "__main__":
    main()
