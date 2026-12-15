"""Wikipedia: lead-paragraph summaries, short descriptions, thumbnails and Wikidata ids for concepts.

Walks `concepts` in id order (ids follow popularity, so the most-viewed pages come first) and asks
the MediaWiki Action API for 20 articles per request. The API's SummaryLoader writes the
ContentNodes from `raw.content.wikipedia` back onto the concepts.

    python -m tangent_ingest wikipedia                          # concepts without a summary
    python -m tangent_ingest wikipedia --missing description    # concepts without a short description
    python -m tangent_ingest wikipedia --titles "Silk Road" "Bloom filter"   # just these (no checkpoint)
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
from typing import Any

import httpx

from ..connector import Connector, Page, Skip
from ..models import ContentNode

API_URL = "https://en.wikipedia.org/w/api.php"
BATCH = 20  # TextExtracts returns at most 20 intro extracts per request
MAX_SUMMARY_CHARS = 1500
# Which concepts count as pending, per --missing mode. Column names come from this fixed map,
# never from user input.
PENDING_COLUMN = {"summary": "summary", "description": "short_description"}

Record = tuple[str, dict | None, str | None]  # requested title, page, why it has no page


class WikipediaConnector(Connector):
    source = "wikipedia"
    rps = 5  # each request carries 20 titles

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--missing", choices=sorted(PENDING_COLUMN), default="summary",
                            help="which concepts to fetch: those without a summary (default) or a description")
        parser.add_argument("--titles", nargs="+", help="fetch just these titles, without a checkpoint")
        parser.add_argument("--concurrency", type=int, default=4)
        parser.add_argument("--page", type=int, default=1000, help="concepts per checkpoint")

    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.page_size = args.page
        self._conn = None

    def headers(self) -> dict[str, str]:
        # Wikimedia asks for a contact in the User-Agent. It goes to Wikimedia only, not to every
        # source, and the .env.example placeholder counts as unset.
        ua = os.getenv("WIKIMEDIA_USER_AGENT", "")
        return super().headers() if not ua or "set-your-contact-here" in ua else {"User-Agent": ua}

    def checkpoint_name(self) -> str | None:
        if self.args.titles:
            return None
        # The original summary run keeps its old file name so an interrupted run still resumes.
        return "backfill-wikipedia" if self.args.missing == "summary" else f"backfill-wikipedia-{self.args.missing}"

    async def open(self) -> None:
        if not self.args.titles:
            import psycopg

            dsn = os.getenv("DATABASE_URL", "postgresql://tangent:tangent@localhost:5432/tangent")
            self._conn = psycopg.connect(dsn, autocommit=True)

    async def close(self) -> None:
        if self._conn:
            self._conn.close()

    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        if self.args.titles:
            return Page(await self._fetch_titles(self.args.titles), None)
        rows = pending_concepts(self._conn, int(cursor or 0), size, self.args.missing)
        if not rows:
            return Page([], None)
        return Page(await self._fetch_titles([t for _, t in rows]), str(rows[-1][0]))

    async def _fetch_titles(self, titles: list[str]) -> list[Record]:
        sem = asyncio.Semaphore(self.args.concurrency)

        async def one(batch: list[str]) -> list[Record]:
            async with sem:
                try:
                    return to_records(batch, await self.fetch_batch(batch))
                except httpx.HTTPError as e:  # after retries: skip this batch, keep the run going
                    print(f"batch failed ({e}); continuing")
                    return [(t, None, "fetch failed") for t in batch]

        batches = [titles[i:i + BATCH] for i in range(0, len(titles), BATCH)]
        return [r for rs in await asyncio.gather(*(one(b) for b in batches)) for r in rs]

    async def fetch_batch(self, titles: list[str]) -> dict:
        """One Action API query for up to 20 titles, following `continue`."""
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
            data = await self.http.get_json(API_URL, {**params, **cont}, retry_after=maxlag_wait)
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

    def normalize(self, record: Record) -> ContentNode:
        title, page, why = record
        if why:
            raise Skip(why)
        node = page_to_node(page)
        if node is None:
            raise Skip("no summary")
        if node.title != title:
            raise Skip("title differs")  # would write onto the wrong concept
        return node

    def describe(self, record: Record) -> str:
        return record[0]


def maxlag_wait(data: dict) -> float | None:
    """Wikimedia answers 200 with error=maxlag when its replicas lag: wait and retry."""
    return 5.0 if data.get("error", {}).get("code") == "maxlag" else None


def to_records(requested: list[str], data: dict) -> list[Record]:
    """Pair each requested title with its page from an Action API response.

    A requested title that is a redirect resolves to a different article; its node would not
    match the concept's title, so it gets no page rather than writing the wrong row.
    """
    query = data.get("query", {})
    redirected = {r["from"] for r in query.get("redirects", [])}
    norm = {n["from"]: n["to"] for n in query.get("normalized", [])}
    by_title = {p["title"]: p for p in query.get("pages", [])}

    records: list[Record] = []
    for title in requested:
        canonical = norm.get(title, title)
        if canonical in redirected:
            records.append((title, None, "redirect"))
            continue
        page = by_title.get(canonical)
        if page is None or page.get("missing") or page.get("invalid"):
            records.append((title, None, "missing"))
        else:
            records.append((title, page, None))
    return records


def page_to_node(page: dict[str, Any]) -> ContentNode | None:
    summary = lead_paragraph(page.get("extract"))
    if not summary:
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


def pending_concepts(conn, after_id: int, limit: int, missing: str = "summary") -> list[tuple[int, str]]:
    column = PENDING_COLUMN[missing]
    # Hidden concepts (lists, dates) are skipped when refreshing descriptions: trails never use them.
    hidden = "" if missing == "summary" else " AND excluded_reason IS NULL"
    return conn.execute(
        f"SELECT id, title FROM concepts WHERE {column} IS NULL{hidden} AND id > %s ORDER BY id LIMIT %s",
        (after_id, limit),
    ).fetchall()
