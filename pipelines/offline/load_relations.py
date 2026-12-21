"""Typed relations between concepts from Wikidata, and trail edges made from them (task 2.8).

1. Fetch: asks the Wikidata Query Service for each concept's facts with a property in PROPERTIES
   whose value is another concept, into `concept_relations`. Skips concepts already asked about, so
   a stopped run resumes.
2. Edges: rebuilds `concept_edges` (source 'wikidata') from those facts, both ways round (Plato is a
   student of Socrates, so Socrates also leads to Plato), for concepts with fewer than FULL
   click edges. The fewer clicks a concept has, the more its facts count; well-read concepts keep
   their click edges alone. Run again after `make clickstream`, `make hygiene` or `make embed`.

    uv run python load_relations.py [--limit N] [--refresh] [--edges-only]
"""

from __future__ import annotations

import argparse
import csv
import io
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx
import psycopg

from load_aliases import SPARQL, chunks, user_agent

BATCH = 1000
WORKERS = 3  # the service allows five queries at once per client
FULL = 10  # with this many click edges a concept needs no help
MAX_EDGES = 10
INVERSE = 0.7  # "Socrates -> Plato" from "Plato: student of Socrates"

# How good a next step each relation makes. Left out on purpose: facts nearly every item has (instance
# of, country, occupation, language) or that say nothing about the topic (eye colour, cause of death).
PROPERTIES: dict[str, tuple[str, float]] = {
    "P737": ("influenced by", 1.0),
    "P1066": ("student of", 1.0),
    "P802": ("student", 1.0),
    "P361": ("part of", 1.0),
    "P527": ("has part", 1.0),
    "P144": ("based on", 1.0),
    "P138": ("named after", 1.0),
    "P1269": ("facet of", 1.0),
    "P135": ("movement", 1.0),
    "P61": ("discoverer or inventor", 1.0),
    "P50": ("author", 1.0),
    "P170": ("creator", 1.0),
    "P800": ("notable work", 1.0),
    "P112": ("founded by", 1.0),
    "P921": ("main subject", 1.0),
    "P463": ("member of", 1.0),
    "P828": ("has cause", 1.0),
    "P1542": ("has effect", 1.0),
    "P461": ("opposite of", 0.9),
    "P2578": ("studies", 0.9),
    "P2283": ("uses", 0.8),
    "P366": ("has use", 0.8),
    "P279": ("subclass of", 0.8),
    "P171": ("parent taxon", 0.8),
    "P186": ("made from", 0.8),
    "P57": ("director", 0.8),
    "P175": ("performer", 0.8),
    "P86": ("composer", 0.8),
    "P58": ("screenwriter", 0.8),
    "P178": ("developer", 0.8),
    "P179": ("part of the series", 0.8),
    "P674": ("characters", 0.8),
    "P607": ("conflict", 0.8),
    "P710": ("participant", 0.7),
    "P26": ("spouse", 0.7),
    "P22": ("father", 0.7),
    "P25": ("mother", 0.7),
    "P40": ("child", 0.7),
    "P3373": ("sibling", 0.7),
    "P101": ("field of work", 0.7),
    "P136": ("genre", 0.6),
    "P161": ("cast member", 0.6),
    "P155": ("follows", 0.6),
    "P156": ("followed by", 0.6),
    "P1303": ("instrument", 0.6),
    "P452": ("industry", 0.6),
    "P749": ("parent organization", 0.6),
    "P127": ("owned by", 0.6),
    "P54": ("sports team", 0.6),
    "P36": ("capital", 0.6),
    "P1376": ("capital of", 0.6),
    "P276": ("location", 0.6),
    "P131": ("located in", 0.5),
    "P1344": ("took part in", 0.5),
    "P108": ("employer", 0.5),
    "P166": ("award", 0.5),
    "P123": ("publisher", 0.5),
    "P264": ("record label", 0.4),
    "P641": ("sport", 0.4),
    "P159": ("headquarters", 0.3),
    "P69": ("educated at", 0.3),
    "P19": ("born in", 0.3),
}

QUERY = "SELECT ?s ?p ?o WHERE {{ VALUES ?s {{ {ids} }} VALUES ?p {{ {props} }} ?s ?p ?o . }}"


def parse(text: str) -> list[tuple[str, str, str]]:
    """The service's CSV (full URIs) -> (subject, property, object) ids; "unknown value" rows dropped."""
    rows = csv.reader(io.StringIO(text))
    next(rows, None)
    out = []
    for row in rows:
        if len(row) == 3:
            s, p, o = (cell.rsplit("/", 1)[-1] for cell in row)
            if o[:1] == "Q" and o[1:].isdigit():
                out.append((s, p, o))
    return out


def fetch(client: httpx.Client, qids: list[str], attempts: int = 6) -> list[tuple[str, str, str]]:
    query = QUERY.format(ids=" ".join(f"wd:{q}" for q in qids), props=" ".join(f"wdt:{p}" for p in PROPERTIES))
    for attempt in range(attempts):
        wait = 2 ** (attempt + 2)
        try:
            r = client.post(SPARQL, data={"query": query}, headers={"Accept": "text/csv"})
        except httpx.TransportError as e:
            print(f"  query service unreachable ({type(e).__name__}), waiting {wait} s", flush=True)
            time.sleep(wait)
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            wait = max(float(r.headers.get("retry-after") or 0), wait)
            print(f"  query service busy (HTTP {r.status_code}), waiting {wait:.0f} s", flush=True)
            time.sleep(wait)
            continue
        r.raise_for_status()
        # A query that hits the 60 s limit mid-answer ends in a Java stack trace: ask for halves.
        if "TimeoutException" in r.text[-20_000:]:
            if len(qids) == 1:
                raise RuntimeError(f"{qids[0]} alone times out")
            half = len(qids) // 2
            return fetch(client, qids[:half], attempts) + fetch(client, qids[half:], attempts)
        return parse(r.text)
    raise RuntimeError(f"gave up after {attempts} attempts")


def fetch_all(conn: psycopg.Connection, limit: int | None, refresh: bool) -> None:
    ids = dict(conn.execute("SELECT qid, id FROM concepts WHERE qid IS NOT NULL AND excluded_reason IS NULL"))
    todo = [q for (q,) in conn.execute(
        "SELECT qid FROM concepts c WHERE qid IS NOT NULL AND excluded_reason IS NULL"
        + ("" if refresh else " AND NOT EXISTS (SELECT 1 FROM concept_relations_fetched f WHERE f.concept_id = c.id)")
        + " ORDER BY pageviews_30d DESC LIMIT %s", (limit,))]
    print(f"{len(todo):,} concepts to ask Wikidata about", flush=True)
    started, done, added = time.monotonic(), 0, 0
    with httpx.Client(headers={"User-Agent": user_agent()}, timeout=120) as client, \
            ThreadPoolExecutor(WORKERS) as pool:
        futures = {pool.submit(fetch, client, batch): batch for batch in chunks(todo, BATCH)}
        try:
            for future in as_completed(futures):
                batch = [ids[q] for q in futures.pop(future)]
                facts = {(ids[s], ids[o], p) for s, p, o in future.result() if s in ids and o in ids and s != o}
                with conn.transaction():
                    conn.execute("DELETE FROM concept_relations WHERE src_id = ANY(%s)", (batch,))
                    with conn.cursor().copy("COPY concept_relations (src_id, dst_id, property) FROM STDIN") as copy:
                        for fact in facts:
                            copy.write_row(fact)
                    conn.execute("INSERT INTO concept_relations_fetched (concept_id) SELECT unnest(%s::bigint[]) "
                                 "ON CONFLICT (concept_id) DO UPDATE SET fetched_at = now()", (batch,))
                done, added = done + len(batch), added + len(facts)
                eta = (len(todo) - done) * (time.monotonic() - started) / done / 60
                print(f"{done:>7,}/{len(todo):,}  {added:,} facts  eta {eta:4.1f} min", flush=True)
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise


# An edge's weight is its relation's strength times how close the two summaries are (two random
# concepts score about 0.44), which favours the specific over the generic: a band's members over its
# home city. Weights sum to the concept's shortage of click edges: 1 with none, 0 from FULL up.
# Built through analyzed temp tables: as one statement Postgres misjudges the sizes and takes minutes.
EDGE_STEPS = [
    """CREATE TEMP TABLE short ON COMMIT DROP AS
    SELECT u.id, 1 - count(d.id)::float8 / %(full)s AS shortage
    FROM concepts u LEFT JOIN concept_edges e ON e.src_id = u.id AND e.source = 'clickstream'
    LEFT JOIN concepts d ON d.id = e.dst_id AND d.excluded_reason IS NULL
    WHERE u.excluded_reason IS NULL
    GROUP BY u.id HAVING count(d.id) < %(full)s""",
    "ANALYZE short",
    """CREATE TEMP TABLE pairs ON COMMIT DROP AS
    SELECT f.src_id, f.dst_id, max(f.strength) AS strength, min(s.shortage) AS shortage
    FROM (SELECT r.src_id, r.dst_id, p.strength FROM concept_relations r JOIN relation_strength p USING (property)
          UNION ALL
          SELECT r.dst_id, r.src_id, p.strength * %(inverse)s FROM concept_relations r
          JOIN relation_strength p USING (property)) f
    JOIN short s ON s.id = f.src_id GROUP BY 1, 2""",
    "ANALYZE pairs",
    "DELETE FROM concept_edges WHERE source = 'wikidata'",
    """INSERT INTO concept_edges (src_id, dst_id, source, weight)
    WITH scored AS (
        SELECT p.*, p.strength * greatest(coalesce(1 - (a.embedding <=> b.embedding), 0.45) - 0.4, 0.02) AS score
        FROM pairs p JOIN concepts a ON a.id = p.src_id
        JOIN concepts b ON b.id = p.dst_id AND b.excluded_reason IS NULL),
    ranked AS (SELECT *, row_number() OVER (PARTITION BY src_id ORDER BY score DESC, dst_id) AS rn FROM scored)
    SELECT src_id, dst_id, 'wikidata', (shortage * score / sum(score) OVER (PARTITION BY src_id))::real
    FROM ranked WHERE rn <= %(max)s""",
]


def build_edges(conn: psycopg.Connection) -> int:
    with conn.transaction():
        conn.execute("CREATE TEMP TABLE relation_strength (property TEXT PRIMARY KEY, strength FLOAT8) ON COMMIT DROP")
        conn.cursor().executemany("INSERT INTO relation_strength VALUES (%s, %s)",
                                  [(p, strength) for p, (_, strength) in PROPERTIES.items()])
        for step in EDGE_STEPS:
            args = {"full": FULL, "max": MAX_EDGES, "inverse": INVERSE} if "%(" in step else None
            made = conn.execute(step, args).rowcount
        return made


def report(conn: psycopg.Connection) -> None:
    before, after, none_before, none_after = conn.execute("""
        WITH usable AS (SELECT id FROM concepts WHERE excluded_reason IS NULL),
        d AS (SELECT u.id, count(DISTINCT t.id) FILTER (WHERE e.source = 'clickstream') AS clicks,
                     count(DISTINCT t.id) AS total
              FROM usable u LEFT JOIN concept_edges e ON e.src_id = u.id LEFT JOIN usable t ON t.id = e.dst_id
              GROUP BY u.id)
        SELECT count(*) FILTER (WHERE clicks < 5), count(*) FILTER (WHERE total < 5),
               count(*) FILTER (WHERE clicks = 0), count(*) FILTER (WHERE total = 0) FROM d""").fetchone()
    print(f"concepts with fewer than 5 next steps: {before:,} -> {after:,}; with none: {none_before:,} -> {none_after:,}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dsn", default="host=localhost port=5432 dbname=tangent user=tangent password=tangent")
    p.add_argument("--limit", type=int, help="ask about at most this many concepts")
    p.add_argument("--refresh", action="store_true", help="ask again about concepts already done")
    p.add_argument("--edges-only", action="store_true", help="rebuild the edges from facts already loaded")
    args = p.parse_args()
    with psycopg.connect(args.dsn, autocommit=True) as conn:
        if not args.edges_only:
            fetch_all(conn, args.limit, args.refresh)
        print(f"{build_edges(conn):,} wikidata edges")
        report(conn)


if __name__ == "__main__":
    main()
