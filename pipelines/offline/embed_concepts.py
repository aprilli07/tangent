"""Embed concept summaries into `concepts.embedding` (halfvec(384), cosine HNSW index).

Embeds "<title>. <summary>" with BAAI/bge-small-en-v1.5 (normalized, so cosine == dot product)
for every usable concept whose embedding is missing or stale: summary changed since it was
embedded, or a different model is configured. Each chunk is committed on its own, so stopping
and re-running continues where it left off.

For a bulk run (many stale rows) the HNSW index is dropped first and rebuilt once at the end:
one bulk build is far faster than updating the graph 200K times.

Usage:
  uv run --group embed python embed_concepts.py [--limit N] [--batch 64] [--device mps]
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence

MODEL = "BAAI/bge-small-en-v1.5"
DIM = 384
MAX_TOKENS = 256  # summaries are capped at ~1,500 chars, so this rarely truncates
BULK_THRESHOLD = 20_000  # above this many stale rows, rebuild the index instead of updating it
INDEX_DDL = "CREATE INDEX IF NOT EXISTS concepts_embedding_hnsw ON concepts USING hnsw (embedding halfvec_cosine_ops)"

STALE = """
    summary IS NOT NULL AND excluded_reason IS NULL
    AND (embedding IS NULL OR embedding_model IS DISTINCT FROM %(model)s OR embedded_at < updated_at)
"""

Encoder = Callable[[Sequence[str]], Sequence[Sequence[float]]]


def text_for(title: str, summary: str) -> str:
    return f"{title}. {summary}"


def to_pgvector(vec: Sequence[float]) -> str:
    """pgvector's text format; float16 storage makes more digits pointless."""
    return "[" + ",".join(f"{x:.5f}" for x in vec) + "]"


def load_encoder(device: str | None, batch: int) -> Encoder:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(MODEL, device=device)
    model.max_seq_length = MAX_TOKENS
    if model.device.type in ("mps", "cuda"):
        # fp16 on GPU: ~35% faster on an M2 (132 vs 99/s), min cosine vs fp32 0.9996 on 2,048
        # real summaries; vectors are stored as float16 (halfvec) anyway.
        model.half()

    def encode(texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return model.encode(list(texts), batch_size=batch, normalize_embeddings=True, convert_to_numpy=True)

    return encode


def embed_chunk(conn, encode: Encoder, rows: list[tuple[int, str, str]], model: str) -> None:
    vectors = encode([text_for(title, summary) for _, title, summary in rows])
    with conn.transaction():
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS emb (id bigint, v text) ON COMMIT DELETE ROWS")
        with conn.cursor().copy("COPY emb (id, v) FROM STDIN") as copy:
            for (cid, _, _), vec in zip(rows, vectors, strict=True):
                if len(vec) != DIM:
                    raise ValueError(f"expected {DIM} dims, got {len(vec)}")
                copy.write_row((cid, to_pgvector(vec)))
        conn.execute(
            """UPDATE concepts c SET embedding = e.v::halfvec, embedding_model = %s, embedded_at = now()
               FROM emb e WHERE e.id = c.id""",
            (model,),
        )


def run(dsn: str, encode: Encoder | None, *, chunk: int, limit: int | None, model: str = MODEL,
        device: str | None = None, batch: int = 64, rebuild_index: bool | None = None) -> int:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        stale = conn.execute(f"SELECT count(*) FROM concepts WHERE {STALE}", {"model": model}).fetchone()[0]
        todo = stale if limit is None else min(stale, limit)
        print(f"{stale:,} concepts need embeddings; doing {todo:,}")
        if todo == 0:
            ensure_index(conn)  # an earlier run may have died before rebuilding it
            return 0
        encode = encode or load_encoder(device, batch)
        bulk = todo >= BULK_THRESHOLD if rebuild_index is None else rebuild_index
        if bulk:
            print("bulk run: dropping the HNSW index, will rebuild it at the end")
            conn.execute("DROP INDEX IF EXISTS concepts_embedding_hnsw")

        done, last_id, started = 0, 0, time.monotonic()
        try:
            while done < todo:
                # Keyset pagination: rows we just embedded are no longer stale, and last_id guards
                # against re-reading a row whose update raced with a summary change.
                rows = conn.execute(
                    f"SELECT id, title, summary FROM concepts WHERE {STALE} AND id > %(after)s "
                    "ORDER BY id LIMIT %(n)s",
                    {"model": model, "after": last_id, "n": min(chunk, todo - done)},
                ).fetchall()
                if not rows:
                    break
                embed_chunk(conn, encode, rows, model)
                done += len(rows)
                last_id = rows[-1][0]
                rate = done / (time.monotonic() - started)
                print(f"embedded {done:>7,}/{todo:,}  {rate:5.0f}/s  eta {(todo - done) / rate / 60:4.1f} min")
        finally:
            if bulk:  # also on Ctrl-C or errors, so similarity search never stays index-less
                ensure_index(conn)
    return done


def ensure_index(conn) -> None:
    if conn.execute("SELECT to_regclass('concepts_embedding_hnsw')").fetchone()[0]:
        return
    print("building HNSW index ...")
    t = time.monotonic()
    # One process with ordinary memory: a parallel build sizes a shared-memory segment to
    # maintenance_work_mem, and Docker gives containers only 64 MB of /dev/shm by default
    # ("could not resize shared memory segment ... No space left on device").
    conn.execute("SET max_parallel_maintenance_workers = 0")
    conn.execute("SET maintenance_work_mem = '512MB'")
    conn.execute(INDEX_DDL)
    print(f"index built in {time.monotonic() - t:.0f}s")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dsn", default="host=localhost port=5432 dbname=tangent user=tangent password=tangent")
    p.add_argument("--limit", type=int, help="embed at most this many concepts")
    p.add_argument("--chunk", type=int, default=2048, help="concepts per committed chunk")
    p.add_argument("--batch", type=int, default=64, help="model batch size (64 was fastest on an M2)")
    p.add_argument("--device", help="cpu, mps or cuda (default: best available)")
    args = p.parse_args()
    run(args.dsn, None, chunk=args.chunk, limit=args.limit, device=args.device, batch=args.batch)


if __name__ == "__main__":
    main()
