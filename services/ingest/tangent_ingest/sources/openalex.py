"""OpenAlex: the most-cited papers in each of its 252 research areas (subfields).

For every subfield, the top `--per-area` English articles and reviews by citation count, so the
mix covers art history as well as machine learning. Each costs one request: about 252 for a full
run, well inside OpenAlex's free daily budget ($0.10 without a key; one list request is $0.0001).
Set OPENALEX_API_KEY in your environment to use your own budget instead of the shared one.

Abstracts are kept only when the paper's open-access copy has an open license (CC BY, BY-SA, CC0
or public domain); other papers keep their title, authors, venue, year and citation count.
OpenAlex's own Wikidata tags are kept as hints for the entity linker (task 2.5), not as links:
they come from a retired classifier and are often off (LSTM is tagged "Term (time)").

    python -m tangent_ingest openalex [--per-area 100] [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import html
import os
import re
from typing import Any

from ..connector import Connector, Page, Skip
from ..models import ContentNode

API = "https://api.openalex.org"
MAX_ABSTRACT_CHARS = 1500
# Licenses that allow showing the abstract, including a shortened one, in any product.
OPEN_LICENSES = {"cc-by": "CC BY", "cc-by-sa": "CC BY-SA", "cc0": "CC0", "public-domain": "Public domain"}
FIELDS = (
    "id,display_name,publication_year,type,cited_by_count,doi,authorships,primary_location,"
    "best_oa_location,open_access,primary_topic,concepts,abstract_inverted_index"
)
HINT_MIN_SCORE = 0.3


class OpenAlexConnector(Connector):
    source = "openalex"
    rps = 5  # OpenAlex allows 10/s

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--per-area", type=int, default=100, help="papers per subfield (max 200)")

    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.page_size = min(args.per_area, 200)
        self.subfields: list[str] = []

    def _params(self, **params: Any) -> dict[str, Any]:
        key = os.getenv("OPENALEX_API_KEY")
        return {**params, "api_key": key} if key else params

    async def open(self) -> None:
        ids: list[str] = []
        page = 1
        while True:
            data = await self.http.get_json(f"{API}/subfields", self._params(**{"per-page": 200, "page": page,
                                                                               "select": "id"}))
            ids += [short_id(r["id"]) for r in data["results"]]
            if len(ids) >= data["meta"]["count"] or not data["results"]:
                break
            page += 1
        self.subfields = sorted(ids, key=int)

    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        """One subfield's most-cited papers; the cursor is the last subfield done."""
        remaining = self.subfields if cursor is None else [s for s in self.subfields if int(s) > int(cursor)]
        if not remaining:
            return Page([], None)
        subfield = remaining[0]
        data = await self.http.get_json(f"{API}/works", self._params(**{
            "filter": f"primary_topic.subfield.id:{subfield},type:article|review,language:en",
            "sort": "cited_by_count:desc",
            "per-page": size,
            "select": FIELDS,
        }))
        return Page(data["results"], subfield if len(remaining) > 1 else None)

    def normalize(self, work: dict) -> ContentNode:
        title = clean_title(work.get("display_name"))
        if not title:
            raise Skip("no title")
        oa = work.get("best_oa_location") or {}
        license_ = OPEN_LICENSES.get(oa.get("license") or "")
        authors = [a["author"]["display_name"] for a in work.get("authorships") or [] if a.get("author")]
        venue = ((work.get("primary_location") or {}).get("source") or {}).get("display_name")
        year, cites = work.get("publication_year"), work.get("cited_by_count") or 0
        topic = work.get("primary_topic") or {}
        url = work.get("doi") or oa.get("landing_page_url") or work["id"]
        return ContentNode(
            source="openalex",
            external_id=short_id(work["id"]),
            kind="paper",
            title=title,
            summary=abstract(work.get("abstract_inverted_index")) if license_ else None,
            description=describe_paper(work.get("type"), year, authors, venue, cites),
            url=url,
            license=license_,
            attribution=", ".join(filter(None, [byline(authors), venue, str(year) if year else None])) or None,
            meta={
                "year": year,
                "cited_by_count": cites,
                "authors": authors[:10],
                "venue": venue,
                "doi": work.get("doi"),
                "open_access_url": (work.get("open_access") or {}).get("oa_url"),
                "topic": topic.get("display_name"),
                "subfield": (topic.get("subfield") or {}).get("display_name"),
                "field": (topic.get("field") or {}).get("display_name"),
                "domain": (topic.get("domain") or {}).get("display_name"),
                "qid_hints": [
                    {"qid": short_id(c["wikidata"]), "name": c["display_name"], "score": round(c["score"], 3),
                     "level": c.get("level")}
                    for c in work.get("concepts") or [] if c.get("wikidata") and c["score"] >= HINT_MIN_SCORE
                ],
            },
        )

    def describe(self, work: dict) -> str:
        return f"{short_id(work.get('id', '?'))} {work.get('display_name') or ''}"[:80]


def short_id(url: str) -> str:
    """https://openalex.org/W123 → W123; https://www.wikidata.org/wiki/Q42 → Q42."""
    return url.rstrip("/").rsplit("/", 1)[-1]


def clean_title(title: str | None) -> str | None:
    """Titles carry markup (<i>E. coli</i>) and entities; cards want plain text."""
    if not title:
        return None
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", title))).strip()
    return text or None


def abstract(inverted: dict[str, list[int]] | None) -> str | None:
    """OpenAlex stores abstracts as word → positions; put the words back in order, capped."""
    if not inverted:
        return None
    positions = {i: word for word, idxs in inverted.items() for i in idxs}
    text = " ".join(positions[i] for i in sorted(positions)).strip()
    if len(text) > MAX_ABSTRACT_CHARS:
        text = text[:MAX_ABSTRACT_CHARS].rsplit(" ", 1)[0] + "…"
    return text or None


def byline(authors: list[str]) -> str | None:
    if not authors:
        return None
    if len(authors) <= 2:
        return " and ".join(authors)
    return f"{authors[0]} et al."


def describe_paper(kind: str | None, year: int | None, authors: list[str], venue: str | None, cites: int) -> str:
    """'Review (2016) by Kaiming He et al. in CVPR, cited 200,000 times'."""
    out = (kind or "paper").capitalize()
    if year:
        out += f" ({year})"
    if by := byline(authors):
        out += f" by {by}"
    if venue:
        out += f" in {venue}"
    return f"{out}, cited {cites:,} times"
