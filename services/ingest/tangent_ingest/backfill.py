"""Bulk backfill: Wikipedia summaries for every concept that doesn't have one yet.

With `--missing description`, re-fetches concepts that have no short description instead (the
column arrived after the first backfill). Each mode keeps its own checkpoint.

Walks `concepts` in id order (ids follow popularity, so the most-viewed pages come first),
fetches 20 articles per request from the MediaWiki Action API and publishes ContentNodes to
`raw.content.wikipedia`. The API's SummaryLoader writes them to Postgres.

Resumable: the checkpoint only advances after Kafka has acknowledged every message of a page,
so a crash or Ctrl-C at any point loses nothing and re-sends at most one page (the loader is
idempotent, so duplicates are harmless).

Usage:
    uv run python -m tangent_ingest.backfill [--missing summary|description] [--limit N] [--rps 5] [--restart] [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from .models import ContentNode
from .wikipedia import DEFAULT_USER_AGENT

API_URL = "https://en.wikipedia.org/w/api.php"
BATCH = 20  # TextExtracts returns at most 20 intro extracts per request
STATE_DIR = Path(__file__).resolve().parents[1] / ".state"
# Which concepts count as pending, per --missing mode. Column names come from this fixed map,
# never from user input.
PENDING_COLUMN = {"summary": "summary", "description": "short_description"}


def state_file(missing: str) -> Path:
    # The original summary run keeps its old file name so an interrupted run still resumes.
    return STATE_DIR / ("backfill-wikipedia.json" if missing == "summary" else f"backfill-wikipedia-{missing}.json")
MAX_SUMMARY_CHARS = 1500


@dataclass
class Checkpoint:
    last_id: int = 0
    sent: int = 0
    missing: int = 0
    failed_batches: int = 0
    missing_titles: list[str] = field(default_factory=list)  # most recent few, for debugging

    @classmethod
    def load(cls, path: Path) -> Checkpoint:
        return cls(**json.loads(path.read_text())) if path.exists() else cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        tmp.replace(path)  # atomic, so a crash never leaves a half-written checkpoint


def lead_paragraph(text: str | None) -> str | None:
    """The intro's first real paragraph (plus the next one if it's very short), capped."""
    if not text:
        return None
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    if not paras:
        return None
    out = paras[0]
    if len(out) < 150 and len(paras) > 1:
        out = f"{out} {paras[1]}"
    out = _tidy(out)
    if len(out) > MAX_SUMMARY_CHARS:
        out = out[:MAX_SUMMARY_CHARS].rsplit(" ", 1)[0] + "…"
    return out


def _tidy(text: str) -> str:
    """Plain-text extracts leave holes where pronunciation/IPA markup was stripped."""
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\(\s*[;,]\s*", "(", text)  # "( ; born 1963)" -> "(born 1963)"
    text = re.sub(r"\(\s*\)\s*", "", text)  # drop now-empty parentheses
    text = re.sub(r"\(\s+", "(", text)
    return re.sub(r"\s+([,.;:])", r"\1", text).strip()


def page_to_node(page: dict) -> ContentNode | None:
    summary = lead_paragraph(page.get("extract"))
    if page.get("missing") or page.get("invalid") or not summary:
        return None
    title = page["title"]
    props = page.get("pageprops") or {}
    qid = props.get("wikibase_item")
    return ContentNode(
        source="wikipedia",
        external_id=str(page["pageid"]),
        kind="article",
        title=title,
        summary=summary,
        description=props.get("wikibase-shortdesc"),
        url=page.get("fullurl") or f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
        media_url=(page.get("thumbnail") or {}).get("source"),
        license="CC BY-SA 4.0",
        attribution=f'Wikipedia contributors, "{title}"',
        qids=[qid] if qid else [],
    )


def parse_batch(requested: list[str], data: dict) -> tuple[list[ContentNode], list[str]]:
    """Turn an Action API response into nodes for the requested titles, plus the titles we missed.

    A requested title that is a redirect resolves to a different article; its node would not
    match the concept's title, so it counts as missed rather than writing the wrong row.
    """
    query = data.get("query", {})
    redirected = {r["from"] for r in query.get("redirects", [])}
    norm = {n["from"]: n["to"] for n in query.get("normalized", [])}
    by_title = {p["title"]: p for p in query.get("pages", [])}

    nodes, missed = [], []
    for title in requested:
        canonical = norm.get(title, title)
        page = None if canonical in redirected else by_title.get(canonical)
        node = page_to_node(page) if page else None
        if node is None or node.title != title:
            missed.append(title)
        else:
            nodes.append(node)
    return nodes, missed


class RateLimiter:
    """Spaces request starts at least 1/rps seconds apart across all workers."""

    def __init__(self, rps: float):
        self._interval = 1.0 / rps
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self._interval
        if delay > 0:
            await asyncio.sleep(delay)


async def fetch_batch(client: httpx.AsyncClient, limiter: RateLimiter, titles: list[str]) -> dict:
    """One Action API query for up to 20 titles, following `continue` and retrying politely."""
    params = {
        "action": "query", "format": "json", "formatversion": "2", "redirects": "1", "maxlag": "5",
        "prop": "extracts|pageimages|pageprops|info",
        "exintro": "1", "explaintext": "1", "exlimit": str(BATCH),
        "piprop": "thumbnail", "pithumbsize": "320", "pilimit": str(BATCH),
        "ppprop": "wikibase_item|wikibase-shortdesc", "inprop": "url",
        "titles": "|".join(titles),
    }
    merged: dict = {"query": {"pages": {}, "redirects": [], "normalized": []}}
    cont: dict = {}
    while True:
        data = await _get_with_retries(client, limiter, {**params, **cont})
        q = data.get("query", {})
        merged["query"]["redirects"] += q.get("redirects", [])
        merged["query"]["normalized"] += q.get("normalized", [])
        for page in q.get("pages", []):  # continuation responses repeat pages with more props filled in
            merged["query"]["pages"].setdefault(page["title"], {}).update(page)
        if "continue" not in data:
            break
        cont = data["continue"]
    merged["query"]["pages"] = list(merged["query"]["pages"].values())
    return merged


async def _get_with_retries(client, limiter, params, attempts: int = 6) -> dict:
    for attempt in range(attempts):
        await limiter.wait()
        try:
            resp = await client.get(API_URL, params=params)
            if resp.status_code == 403:
                raise SystemExit("Wikimedia returned 403: set WIKIMEDIA_USER_AGENT to 'AppName/version (contact)'")
            if resp.status_code in (429, 500, 502, 503, 504):
                raise _Retry(float(resp.headers.get("retry-after", 0) or 0))
            resp.raise_for_status()
            data = resp.json()
            if data.get("error", {}).get("code") == "maxlag":  # Wikimedia servers are busy: back off
                raise _Retry(float(resp.headers.get("retry-after", 5) or 5))
            return data
        except (_Retry, httpx.TransportError) as e:
            if attempt == attempts - 1:
                raise
            hint = e.after if isinstance(e, _Retry) else 0
            await asyncio.sleep(max(hint, 2**attempt) + random.random())
    raise AssertionError("unreachable")


class _Retry(Exception):
    def __init__(self, after: float):
        self.after = after


def pending_concepts(conn, after_id: int, limit: int, missing: str = "summary") -> list[tuple[int, str]]:
    column = PENDING_COLUMN[missing]
    # Hidden concepts (lists, dates) are skipped when refreshing descriptions: trails never use them.
    hidden = "" if missing == "summary" else " AND excluded_reason IS NULL"
    return conn.execute(
        f"SELECT id, title FROM concepts WHERE {column} IS NULL{hidden} AND id > %s ORDER BY id LIMIT %s",
        (after_id, limit),
    ).fetchall()


async def run(args) -> None:
    import psycopg

    state_path = state_file(args.missing)
    state = Checkpoint() if args.restart else Checkpoint.load(state_path)
    producer = None
    if not args.dry_run:
        from .kafka import ContentProducer

        producer = ContentProducer()

    headers = {"User-Agent": os.getenv("WIKIMEDIA_USER_AGENT", DEFAULT_USER_AGENT)}
    limiter = RateLimiter(args.rps)
    sem = asyncio.Semaphore(args.concurrency)
    dsn = os.getenv("DATABASE_URL", "postgresql://tangent:tangent@localhost:5432/tangent")
    started, done_this_run = time.monotonic(), 0
    print(f"resuming after concept id {state.last_id} ({state.sent} sent so far)" if state.last_id else "starting")

    async with httpx.AsyncClient(headers=headers, timeout=30) as client:
        with psycopg.connect(dsn, autocommit=True) as conn:
            while args.limit is None or done_this_run < args.limit:
                page_size = args.page if args.limit is None else min(args.page, args.limit - done_this_run)
                rows = pending_concepts(conn, state.last_id, page_size, args.missing)
                if not rows:
                    break
                titles = [t for _, t in rows]
                batches = [titles[i:i + BATCH] for i in range(0, len(titles), BATCH)]

                async def one(batch: list[str]):
                    async with sem:
                        try:
                            return parse_batch(batch, await fetch_batch(client, limiter, batch))
                        except (httpx.HTTPError, _Retry) as e:
                            print(f"batch failed after retries ({e!r}); continuing")
                            state.failed_batches += 1
                            return [], batch

                for nodes, missed in await asyncio.gather(*(one(b) for b in batches)):
                    for node in nodes:
                        if producer:
                            producer.send(node)
                        elif args.dry_run and done_this_run < 3:
                            print(node.model_dump_json(indent=2))
                    state.sent += len(nodes)
                    state.missing += len(missed)
                    state.missing_titles = (state.missing_titles + missed)[-50:]

                if producer and producer.flush_all() > 0:
                    raise SystemExit("Kafka did not acknowledge every message; checkpoint not advanced, re-run to resume")
                state.last_id = rows[-1][0]
                done_this_run += len(rows)
                if not args.dry_run:
                    state.save(state_path)
                rate = done_this_run / (time.monotonic() - started)
                print(f"id {state.last_id:>7}  sent {state.sent:>7}  missing {state.missing:>5}  {rate:5.0f}/s")

    print(f"done: {state.sent} sent, {state.missing} missing, {state.failed_batches} failed batches")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--missing", choices=sorted(PENDING_COLUMN), default="summary",
                   help="which concepts to fetch: those without a summary (default) or without a description")
    p.add_argument("--limit", type=int, help="stop after this many concepts (default: all)")
    p.add_argument("--rps", type=float, default=5, help="max requests per second to Wikipedia (20 titles each)")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--page", type=int, default=1000, help="concepts per checkpoint")
    p.add_argument("--restart", action="store_true", help="ignore the checkpoint and start from the top")
    p.add_argument("--dry-run", action="store_true", help="fetch and print, don't send or checkpoint")
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()
