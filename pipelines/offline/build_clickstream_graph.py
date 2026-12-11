"""Build the concept graph from one month of English Wikipedia clickstream.

Clickstream rows are (prev, curr, type, n): n people went from article `prev` to `curr` that
month (counts under 10 are dropped by Wikimedia). We keep:
  * concepts: the top --top-concepts articles by inbound clicks (popularity proxy), with where
              their traffic came from (other articles, no referrer) and how much of it clicked on;
              graph_hygiene.py uses these to spot bot traffic
  * edges:    type == 'link' between kept concepts, top --edges-per-node per source article,
              weight = share of the source's kept outgoing clicks

Usage:
  uv run python build_clickstream_graph.py                    # latest month, download (~450 MB)
  uv run python build_clickstream_graph.py --month 2026-11
  uv run python build_clickstream_graph.py --input data/x.tsv.gz --top-concepts 200000
  uv run python build_clickstream_graph.py --load             # also load into local Postgres
"""

import argparse
import os
import re
from pathlib import Path

import duckdb
import httpx

BASE = "https://dumps.wikimedia.org/other/clickstream/"
DATA = Path(__file__).parent / "data"
HEADERS = {"User-Agent": os.getenv("WIKIMEDIA_USER_AGENT", "TangentDev/0.1 (local development) httpx")}


def latest_month() -> str:
    html = httpx.get(BASE, headers=HEADERS, timeout=30).text
    months = re.findall(r'href="(\d{4}-\d{2})/"', html)
    if not months:
        raise SystemExit("Could not find any clickstream months at " + BASE)
    return max(months)


def download(month: str) -> Path:
    DATA.mkdir(exist_ok=True)
    name = f"clickstream-enwiki-{month}.tsv.gz"
    dest = DATA / name
    if dest.exists():
        print(f"using cached {dest}")
        return dest
    tmp = dest.with_suffix(".part")
    print(f"downloading {name} ...")
    with httpx.stream("GET", f"{BASE}{month}/{name}", headers=HEADERS, timeout=None, follow_redirects=True) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    tmp.rename(dest)
    return dest


def _unescape(col: str) -> str:
    """SQL for one clickstream title column, undoing the dump's quoting of titles that contain \"."""
    return (f"CASE WHEN length({col}) >= 2 AND starts_with({col}, '\"') AND ends_with({col}, '\"') "
            f"THEN replace({col}[2:-2], '\\\"', '\"') ELSE {col} END")


def build(con: duckdb.DuckDBPyConnection, path: Path, top_concepts: int, edges_per_node: int) -> None:
    # Titles containing a double quote arrive wrapped in quotes with inner quotes as \" (e.g.
    # "\"Weird_Al\"_Yankovic"); backslashes anywhere else are literal (the album O\I).
    con.execute(f"""
        CREATE OR REPLACE TABLE clicks AS
        SELECT {_unescape('prev')} AS prev, {_unescape('curr')} AS curr, type, n
        FROM read_csv('{path.as_posix()}', delim='\t', header=false, quote='', escape='',
            columns={{'prev': 'VARCHAR', 'curr': 'VARCHAR', 'type': 'VARCHAR', 'n': 'BIGINT'}})
    """)
    con.execute("""
        CREATE OR REPLACE TABLE out_clicks AS
        SELECT prev AS raw, sum(n) AS out_link FROM clicks WHERE type = 'link' GROUP BY prev
    """)
    # Give each kept concept an integer id, translate link rows to (int, int, n) once, and do all
    # ranking on integers. Sorting/windowing ~30M rows of title strings spilled 30+ GB to disk.
    con.execute(f"""
        CREATE OR REPLACE TABLE top AS
        SELECT row_number() OVER (ORDER BY inbound_clicks DESC, raw) AS cid, raw, inbound_clicks,
               in_link, in_direct
        FROM (
            SELECT curr AS raw, sum(n) AS inbound_clicks,
                   coalesce(sum(n) FILTER (WHERE type = 'link'), 0) AS in_link,
                   coalesce(sum(n) FILTER (WHERE prev = 'other-empty'), 0) AS in_direct
            FROM clicks
            WHERE curr <> 'Main_Page'
              AND NOT ends_with(curr, '_(disambiguation)')  -- navigation pages, not concepts
            GROUP BY curr
            ORDER BY inbound_clicks DESC
            LIMIT {top_concepts}
        )
    """)
    con.execute("""
        CREATE OR REPLACE TABLE concepts AS
        SELECT replace(t.raw, '_', ' ') AS title, t.inbound_clicks, t.in_link, t.in_direct,
               coalesce(o.out_link, 0) AS out_link
        FROM top t LEFT JOIN out_clicks o USING (raw) ORDER BY t.cid
    """)
    con.execute("DROP TABLE out_clicks")
    con.execute("""
        CREATE OR REPLACE TABLE link_ids AS
        SELECT s.cid AS src, d.cid AS dst, c.n
        FROM clicks c
        JOIN top s ON s.raw = c.prev
        JOIN top d ON d.raw = c.curr
        WHERE c.type = 'link' AND s.cid <> d.cid
    """)
    con.execute("DROP TABLE clicks")  # free the big table before sorting
    con.execute(f"""
        CREATE OR REPLACE TABLE edge_ids AS
        SELECT src, dst, n FROM link_ids
        QUALIFY row_number() OVER (PARTITION BY src ORDER BY n DESC, dst) <= {edges_per_node}
    """)
    con.execute("""
        CREATE OR REPLACE TABLE edges AS
        SELECT replace(s.raw, '_', ' ') AS src, replace(d.raw, '_', ' ') AS dst, e.n,
               e.n::DOUBLE / sum(e.n) OVER (PARTITION BY e.src) AS weight
        FROM edge_ids e JOIN top s ON s.cid = e.src JOIN top d ON d.cid = e.dst
    """)
    DATA.mkdir(exist_ok=True)
    con.execute(f"COPY concepts TO '{(DATA / 'concepts.parquet').as_posix()}' (FORMAT parquet)")
    con.execute(f"COPY edges TO '{(DATA / 'edges.parquet').as_posix()}' (FORMAT parquet)")
    nc = con.execute("SELECT count(*) FROM concepts").fetchone()[0]
    ne = con.execute("SELECT count(*) FROM edges").fetchone()[0]
    print(f"concepts: {nc:,}  edges: {ne:,}  -> {DATA}/concepts.parquet, edges.parquet")


def load(con: duckdb.DuckDBPyConnection, dsn: str) -> None:
    """Upsert concepts and replace clickstream edges in Postgres via DuckDB's postgres extension."""
    con.execute("INSTALL postgres; LOAD postgres;")
    con.execute(f"ATTACH '{dsn}' AS pg (TYPE postgres)")
    # Older builds stored escaped titles ("\"Weird Al\" Yankovic"). Rename them in place so their
    # ids (and anything pointing at them) survive, unless the clean title already exists.
    con.execute(r"""CALL postgres_execute('pg', $$
        UPDATE concepts c SET title = replace(substr(c.title, 2, length(c.title) - 2), '\"', '"'),
                              summary = NULL, updated_at = now()
        WHERE c.title LIKE '"%"' AND strpos(c.title, '\"') > 0
          AND NOT EXISTS (SELECT 1 FROM concepts o
                          WHERE o.title = replace(substr(c.title, 2, length(c.title) - 2), '\"', '"'))
    $$)""")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE new_concepts AS
        SELECT c.title, c.inbound_clicks FROM concepts c
        WHERE c.title NOT IN (SELECT title FROM pg.public.concepts)
    """)
    con.execute("""
        INSERT INTO pg.public.concepts (title, pageviews_30d)
        SELECT title, inbound_clicks FROM new_concepts
    """)
    # Bulk-update traffic stats through a staging table: one UPDATE ... FROM instead of 200K+ updates.
    con.execute("""CALL postgres_execute('pg', 'CREATE UNLOGGED TABLE IF NOT EXISTS concept_traffic_staging
        (title text, inbound bigint, in_link bigint, in_direct bigint, out_link bigint)')""")
    con.execute("CALL postgres_execute('pg', 'TRUNCATE concept_traffic_staging')")  # leftovers of a failed run
    con.execute("INSERT INTO pg.public.concept_traffic_staging "
                "SELECT title, inbound_clicks, in_link, in_direct, out_link FROM concepts")
    con.execute("""CALL postgres_execute('pg', $$
        UPDATE concepts c SET pageviews_30d = s.inbound, in_link_30d = s.in_link,
                              in_direct_30d = s.in_direct, out_link_30d = s.out_link
        FROM concept_traffic_staging s WHERE s.title = c.title
    $$)""")
    con.execute("CALL postgres_execute('pg', 'TRUNCATE concept_traffic_staging')")
    con.execute("CREATE OR REPLACE TEMP TABLE ids AS SELECT id, title FROM pg.public.concepts")
    con.execute("CALL postgres_execute('pg', 'DELETE FROM concept_edges WHERE source = ''clickstream''')")
    con.execute("""
        INSERT INTO pg.public.concept_edges (src_id, dst_id, source, weight)
        SELECT s.id, d.id, 'clickstream', e.weight::REAL
        FROM edges e JOIN ids s ON s.title = e.src JOIN ids d ON d.title = e.dst
    """)
    print("loaded into Postgres. Next: graph_hygiene.py, then `make backfill` for any new titles.")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--month", help="YYYY-MM; default: latest available")
    p.add_argument("--input", type=Path, help="use a local clickstream .tsv(.gz) instead of downloading")
    p.add_argument("--top-concepts", type=int, default=1_000_000)
    p.add_argument("--edges-per-node", type=int, default=30)
    p.add_argument("--memory-limit", default="3GB", help="DuckDB memory cap; spills to disk beyond it")
    p.add_argument("--load", action="store_true", help="load results into local Postgres")
    p.add_argument("--dsn", default="host=localhost port=5432 dbname=tangent user=tangent password=tangent")
    args = p.parse_args()

    path = args.input or download(args.month or latest_month())
    # On-disk database + memory cap so DuckDB spills to disk instead of running out of RAM
    # (the full month is ~30M+ rows; an 8 GB laptop OOMs fully in memory).
    DATA.mkdir(exist_ok=True)
    con = duckdb.connect(str(DATA / "work.duckdb"))
    con.execute(f"SET memory_limit = '{args.memory_limit}'")
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET max_temp_directory_size = '10GiB'")  # fail fast instead of filling the disk
    con.execute(f"SET temp_directory = '{(DATA / 'tmp').as_posix()}'")
    build(con, path, args.top_concepts, args.edges_per_node)
    if args.load:
        load(con, args.dsn)


if __name__ == "__main__":
    main()
