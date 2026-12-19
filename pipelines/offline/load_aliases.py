"""Load English labels and aliases from Wikidata into `concept_aliases` (task 2.5).

Asks the Wikidata Query Service about 1,000 items at a time, most-read concepts first (about 190
queries, under an hour for 193K concepts; a batch that runs into the service's 60 s limit comes
back cut off and is split in half) (the item API answered 429 every few requests and would
have taken hours). Skips concepts already done, so a stopped run resumes.

    uv run python load_aliases.py [--limit N] [--refresh]
"""

from __future__ import annotations

import argparse
import os
import time
from collections import defaultdict
from collections.abc import Iterable

import httpx
import psycopg

SPARQL = "https://query.wikidata.org/sparql"
BATCH = 1000
DEFAULT_USER_AGENT = "TangentDev/0.1 (local development; https://github.com/) httpx"
MAX_ALIAS_CHARS = 200
# Wikidata moved many names to the language-neutral "mul": Douglas Adams has no "en" label.
QUERY = """SELECT ?item ?name WHERE {{ VALUES ?item {{ {ids} }} ?item rdfs:label|skos:altLabel ?name .
FILTER(LANG(?name) = "en" || LANG(?name) = "mul") }}"""


def user_agent() -> str:
    """Wikimedia asks for a contact; the .env.example placeholder counts as unset."""
    ua = os.getenv("WIKIMEDIA_USER_AGENT", "")
    return DEFAULT_USER_AGENT if not ua or "set-your-contact-here" in ua else ua


def aliases_of(names: Iterable[str], title: str) -> set[str]:
    """Names other than the title itself, without blanks or anything too long to be a name."""
    return {" ".join(n.split()) for n in names if n and n.strip() and len(n) <= MAX_ALIAS_CHARS} - {title}


def fetch(client: httpx.Client, qids: list[str], attempts: int = 6) -> dict[str, list[str]]:
    """QID → its English and language-neutral labels and aliases."""
    query = QUERY.format(ids=" ".join(f"wd:{q}" for q in qids))
    for attempt in range(attempts):
        try:
            r = client.post(SPARQL, data={"query": query}, headers={"Accept": "application/sparql-results+json"})
        except httpx.TransportError as e:  # a timeout or dropped connection: wait and ask again
            print(f"  query service unreachable ({type(e).__name__}), waiting {2 ** (attempt + 2)} s")
            time.sleep(2 ** (attempt + 2))
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            wait = max(float(r.headers.get("retry-after") or 0), 2 ** (attempt + 2))
            print(f"  query service busy (HTTP {r.status_code}), waiting {wait:.0f} s")
            time.sleep(wait)
            continue
        r.raise_for_status()
        try:
            rows = r.json()["results"]["bindings"]
        except ValueError:  # cut off at the 60 s query limit: ask about each half instead
            if len(qids) == 1:
                raise
            half = len(qids) // 2
            return {**fetch(client, qids[:half], attempts), **fetch(client, qids[half:], attempts)}
        names: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            names[row["item"]["value"].rsplit("/", 1)[-1]].append(row["name"]["value"])
        return names
    raise RuntimeError(f"gave up after {attempts} attempts")


def chunks(rows: list, n: int) -> Iterable[list]:
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


def run(dsn: str, limit: int | None, refresh: bool) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn, httpx.Client(
            headers={"User-Agent": user_agent()}, timeout=120) as client:
        rows = conn.execute(
            "SELECT id, qid, title FROM concepts WHERE qid IS NOT NULL AND excluded_reason IS NULL"
            + ("" if refresh else " AND aliases_fetched_at IS NULL") + " ORDER BY pageviews_30d DESC LIMIT %s",
            (limit,)).fetchall()
        print(f"{len(rows):,} concepts to ask Wikidata about")
        started, done, added = time.monotonic(), 0, 0
        for batch in chunks(rows, BATCH):
            names = fetch(client, [qid for _, qid, _ in batch])
            pairs = [(cid, a) for cid, qid, title in batch for a in aliases_of(names.get(qid, []), title)]
            with conn.transaction():
                ids = [cid for cid, _, _ in batch]
                conn.execute("DELETE FROM concept_aliases WHERE concept_id = ANY(%s)", (ids,))
                with conn.cursor().copy("COPY concept_aliases (concept_id, alias) FROM STDIN") as copy:
                    for pair in pairs:
                        copy.write_row(pair)
                conn.execute("UPDATE concepts SET aliases_fetched_at = now() WHERE id = ANY(%s)", (ids,))
            done, added = done + len(batch), added + len(pairs)
            rate = done / (time.monotonic() - started)
            print(f"{done:>7,}/{len(rows):,}  {added:,} aliases  eta {(len(rows) - done) / rate / 60:4.1f} min",
                  flush=True)
        print(f"done: {done:,} concepts, {added:,} aliases")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dsn", default="host=localhost port=5432 dbname=tangent user=tangent password=tangent")
    p.add_argument("--limit", type=int, help="ask about at most this many concepts")
    p.add_argument("--refresh", action="store_true", help="ask again about concepts already done")
    args = p.parse_args()
    run(args.dsn, args.limit, args.refresh)


if __name__ == "__main__":
    main()
