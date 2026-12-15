"""The Metropolitan Museum of Art: public-domain objects with images.

All highlights (the museum's own picks, about 2,000) first, then up to `--per-department` others
from each department, so armor and musical instruments aren't drowned out by 100K+ prints. Search
gives ids only, so every object costs one request. The Met needs no key and documents 80 requests a
second, but in practice its firewall answers 403 above about one, so a full run takes 1.5 hours.
Only objects the Met marks `isPublicDomain` are kept: their images and data are CC0.

    python -m tangent_ingest met [--per-department 200] [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib

import httpx

from ..connector import Connector, Page, Skip
from ..models import ContentNode
from ..text import plain

API = "https://collectionapi.metmuseum.org/public/collection"
SEARCH_PAGE = 500  # the most one search request returns
SEARCH_DEPTH = 10_000  # search can't page past this many results
HIGHLIGHTS = 0  # department ids start at 1

Record = tuple[int, dict | None, str | None]  # object id, object, why it has none


class MetConnector(Connector):
    source = "met"
    rps = 1
    page_size = 100
    blocks_are_temporary = True

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--per-department", type=int, default=200, help="objects besides highlights")

    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.groups: list[int] = []
        self._picked: tuple[int, list[int]] | None = None

    async def open(self) -> None:
        data = await self.http.get_json(f"{API}/v1/departments")
        self.groups = [HIGHLIGHTS, *sorted(d["departmentId"] for d in data["departments"])]

    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        """The cursor is "<department>:<objects done>"; department 0 is the highlights."""
        group, done = (int(x) for x in cursor.split(":")) if cursor else (HIGHLIGHTS, 0)
        ids = await self._pick(group)
        batch = ids[done:done + size]
        records = list(await asyncio.gather(*(self._object(i) for i in batch)))
        if done + len(batch) < len(ids):
            return Page(records, f"{group}:{done + len(batch)}")
        later = [g for g in self.groups if g > group]
        return Page(records, f"{later[0]}:0" if later else None)

    async def _pick(self, group: int) -> list[int]:
        """The ids to fetch for one group, the same on every run so a resumed one lines up."""
        if self._picked and self._picked[0] == group:
            return self._picked[1]
        params = {"hasImages": "true", "isHighlight": "true" if group == HIGHLIGHTS else "false"}
        if group != HIGHLIGHTS:
            params["departmentId"] = str(group)
        first = await self._search(params, 0)
        offsets = range(SEARCH_PAGE, min(first["total"], SEARCH_DEPTH), SEARCH_PAGE)
        rest = await asyncio.gather(*(self._search(params, o) for o in offsets))
        ids = sorted({i for d in (first, *rest) for i in d["objectIDs"] or []})
        if group != HIGHLIGHTS:
            # Neighbouring ids are often near-duplicates (a set of buttons), so take a spread.
            ids = sorted(ids, key=lambda i: hashlib.sha1(str(i).encode()).digest())[:self.args.per_department]
        self._picked = (group, ids)
        return ids

    async def _search(self, params: dict, offset: int) -> dict:
        return await self.http.get_json(f"{API}/v1.1/search", {**params, "offset": offset, "limit": SEARCH_PAGE})

    async def _object(self, object_id: int) -> Record:
        try:
            return object_id, await self.http.get_json(f"{API}/v1/objects/{object_id}"), None
        except httpx.HTTPStatusError as e:
            return object_id, None, "not found" if e.response.status_code == 404 else "fetch failed"
        except httpx.HTTPError:  # after retries: skip this object, keep the run going
            return object_id, None, "fetch failed"

    def normalize(self, record: Record) -> ContentNode:
        object_id, o, why = record
        if o is None:
            raise Skip(why or "not found")
        if not o.get("isPublicDomain"):
            raise Skip("not public domain")
        image = o.get("primaryImageSmall") or o.get("primaryImage")
        if not image:
            raise Skip("no image")
        title = plain(o.get("title")) or plain(o.get("objectName"))
        if not title:
            raise Skip("no title")
        artist, date = plain(o.get("artistDisplayName")), plain(o.get("objectDate"))
        culture = plain(o.get("culture")) or plain(o.get("period")) or plain(o.get("country"))
        medium, name = plain(o.get("medium")), plain(o.get("objectName"))
        hints = [(o.get("objectWikidata_URL"), title, "object"), (o.get("artistWikidata_URL"), artist, "artist")]
        hints += [(t.get("Wikidata_URL"), t.get("term"), "tag") for t in o.get("tags") or []]
        return ContentNode(
            source="met",
            external_id=str(object_id),
            kind="object",
            title=title,
            description=describe_object(name, date, artist or culture, medium),
            url=o.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{object_id}",
            media_url=image,
            license="CC0",
            attribution=", ".join(filter(None, [artist, "The Metropolitan Museum of Art"])),
            meta={
                "date": date,
                "artist": artist,
                "culture": culture,
                "medium": medium,
                "object_name": name,
                "department": o.get("department"),
                "credit_line": plain(o.get("creditLine")),
                "highlight": bool(o.get("isHighlight")),
                "tags": [t["term"] for t in o.get("tags") or [] if t.get("term")],
                # The object's own Wikidata entry, its artist and what it depicts: the linker (2.5) picks.
                "qid_hints": [{"qid": u.rstrip("/").rsplit("/", 1)[-1], "name": n, "role": r} for u, n, r in hints if u],
            },
        )

    def describe(self, record: Record) -> str:
        return f"{record[0]} {(record[1] or {}).get('title') or ''}".strip()[:80]


def describe_object(name: str | None, date: str | None, maker: str | None, medium: str | None) -> str | None:
    """'Painting (1889), Vincent van Gogh, oil on canvas'."""
    if date and date.startswith("(") and date.endswith(")"):
        date = date[1:-1]
    head = f"{name or 'Object'} ({date})" if date else name
    if medium:
        medium = medium[0].lower() + medium[1:]
    return ", ".join(filter(None, [head, maker, medium])) or None
