"""Builds the training lists: a source topic, its nearest topics by meaning, and what readers clicked.

Labels, from one month of Wikipedia's clickstream (pairs clicked fewer than 10 times aren't published):
0 not clicked, 1 clicked, 2 among the source article's ten most clicked links, 3 among its top three.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import psycopg

from .features import NAMES, Topic, rows

NEAREST = 30  # as in the API: tangent.trails.similar-neighbors


@dataclass(frozen=True)
class Lists:
    """`x` has one row per candidate; list i is rows NEAREST*i to NEAREST*(i+1), closest first."""

    sources: np.ndarray  # concept ids
    candidates: np.ndarray  # ids, lists x NEAREST
    x: np.ndarray
    labels: np.ndarray  # lists x NEAREST

    def where(self, keep: np.ndarray) -> "Lists":
        return Lists(self.sources[keep], self.candidates[keep], self.x[np.repeat(keep, NEAREST)], self.labels[keep])


def _title(col: str) -> str:
    """As in pipelines/offline/build_clickstream_graph.py: titles with quotes in them arrive escaped."""
    return (f"replace(CASE WHEN length({col}) >= 2 AND starts_with({col}, '\"') AND ends_with({col}, '\"') "
            f"THEN replace({col}[2:-2], '\\\"', '\"') ELSE {col} END, '_', ' ')")


def read_month(dump: Path, titles: dict[str, int], sources: np.ndarray, cache: Path):
    """@return (direct arrivals by concept id, {(source, candidate): label}) for one month's dump"""
    import duckdb  # only needed here

    con = duckdb.connect()
    con.execute(f"SET memory_limit = '2GB'; SET temp_directory = '{cache.as_posix()}'; SET preserve_insertion_order = false")
    con.execute("CREATE TABLE ids (title VARCHAR, id BIGINT, source BOOLEAN)")
    chosen = set(sources.tolist())
    names = list(titles)
    table = {"title": np.array(names, dtype=object), "id": np.array([titles[t] for t in names]),
             "source": np.array([titles[t] in chosen for t in names])}
    con.register("numpy_ids", table)
    con.execute("INSERT INTO ids SELECT title, id, source FROM numpy_ids")
    clicks = f"""read_csv('{dump.as_posix()}', delim='\t', header=false, quote='', escape='',
        columns={{'prev': 'VARCHAR', 'curr': 'VARCHAR', 'type': 'VARCHAR', 'n': 'BIGINT'}})"""
    con.execute(f"""CREATE TABLE used AS
        SELECT s.id AS src, d.id AS dst, c.n FROM (
            SELECT CASE WHEN prev = 'other-empty' THEN prev ELSE {_title('prev')} END AS prev, {_title('curr')} AS curr, type, n
            FROM {clicks} WHERE type = 'link' OR prev = 'other-empty') c
        JOIN ids d ON d.title = c.curr
        LEFT JOIN ids s ON s.title = c.prev AND s.source AND c.type = 'link'
        WHERE c.prev = 'other-empty' OR s.id IS NOT NULL""")
    direct = dict(con.execute("SELECT dst, sum(n)::BIGINT FROM used WHERE src IS NULL GROUP BY 1").fetchall())
    ranked = con.execute("""SELECT src, dst, row_number() OVER (PARTITION BY src ORDER BY n DESC, dst) AS place
        FROM used WHERE src IS NOT NULL AND src <> dst""").fetchall()
    return direct, {(s, d): 3 if place <= 3 else 2 if place <= 10 else 1 for s, d, place in ranked}


def load_concepts(conn: psycopg.Connection):
    ids, titles, texts, vectors = [], [], [], []
    with conn.cursor(name="concepts") as cur:
        cur.itersize = 5000
        cur.execute("""SELECT id, title, coalesce(summary, ''), category, halfvec_send(embedding)
            FROM concepts WHERE excluded_reason IS NULL AND embedding IS NOT NULL ORDER BY id""")
        for id_, title, summary, category, vector in cur:
            ids.append(id_)
            titles.append(title)
            texts.append((summary, category))
            vectors.append(np.frombuffer(vector, dtype=">f2", offset=4).astype(np.float32))
    v = np.stack(vectors)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    return np.array(ids), titles, texts, v


def nearest(vectors: np.ndarray, rows_: np.ndarray, batch: int = 256):
    """Exact, unlike the index the API uses, which finds 97% of these."""
    near = np.empty((len(rows_), NEAREST), dtype=np.int64)
    sims = np.empty((len(rows_), NEAREST), dtype=np.float32)
    for at in range(0, len(rows_), batch):
        part = rows_[at:at + batch]
        s = vectors[part] @ vectors.T
        s[np.arange(len(part)), part] = -1  # not itself
        top = np.argpartition(-s, NEAREST, axis=1)[:, :NEAREST]
        value = np.take_along_axis(s, top, axis=1)
        order = np.argsort(-value, axis=1, kind="stable")
        near[at:at + batch] = np.take_along_axis(top, order, axis=1)
        sims[at:at + batch] = np.take_along_axis(value, order, axis=1)
    return near, sims


def build(conn: psycopg.Connection, before: Path, after: Path, count: int, seed: int, cache: Path) -> tuple[Lists, Lists]:
    """The same lists labelled with each month. Popularity comes from the earlier month in both, as it would
    when predicting the later one."""
    ids, titles, texts, vectors = load_concepts(conn)
    picked = np.sort(np.random.default_rng(seed).choice(len(ids), min(count, len(ids)), replace=False))
    near, sims = nearest(vectors, picked)
    del vectors
    by_title = dict(zip(titles, ids.tolist(), strict=True))
    direct, early = read_month(before, by_title, ids[picked], cache)
    _, late = read_month(after, by_title, ids[picked], cache)
    facts: dict[tuple[int, int], int] = {}
    for s, d, n in conn.execute("SELECT src_id, dst_id, count(*) FROM concept_relations GROUP BY 1, 2"):
        facts[s, d] = n

    topics: dict[int, Topic] = {}

    def topic(row: int) -> Topic:
        if row not in topics:
            topics[row] = Topic(titles[row], *texts[row], direct.get(int(ids[row]), 0))
        return topics[row]

    x = np.empty((len(picked) * NEAREST, len(NAMES)), dtype=np.float32)
    for i, row in enumerate(picked):
        s = int(ids[row])
        x[i * NEAREST:(i + 1) * NEAREST] = rows(topic(row), [
            (topic(c), float(sim), facts.get((s, int(ids[c])), 0), facts.get((int(ids[c]), s), 0))
            for c, sim in zip(near[i], sims[i], strict=True)])
    candidates = ids[near]

    def labelled(clicked: dict) -> Lists:
        labels = np.array([[clicked.get((int(s), int(c)), 0) for c in cs] for s, cs in zip(ids[picked], candidates, strict=True)])
        return Lists(ids[picked], candidates, x, labels)

    return labelled(early), labelled(late)
