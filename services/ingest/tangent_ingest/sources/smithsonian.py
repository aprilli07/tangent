"""Smithsonian Open Access: CC0 objects with images, a set number from each museum below.

The full set is 5 million records, nearly all of them pressed plants and pinned insects, so the
museums are chosen by hand. Titles repeat a lot ("Dish", "Chair"), so each museum keeps the first
object with a given title. Needs a free key from https://api.data.gov/signup in
SMITHSONIAN_API_KEY (1,000 requests an hour; a full run takes about 40).

    python -m tangent_ingest smithsonian [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import os
import re

from ..connector import Connector, Fatal, Page, Skip
from ..models import ContentNode
from ..text import plain, shorten
from .met import describe_object

API = "https://api.si.edu/openaccess/api/v1.0/search"
# Museum code → (name, most records to look at).
MUSEUMS: dict[str, tuple[str, int]] = {
    "SAAM": ("Smithsonian American Art Museum", 5500),
    "NPG": ("National Portrait Gallery", 3000),
    "NASM": ("National Air and Space Museum", 2500),
    "NMAH": ("National Museum of American History", 4000),
    "NMAAHC": ("National Museum of African American History and Culture", 3000),
    "CHNDM": ("Cooper Hewitt, Smithsonian Design Museum", 2500),
    "NPM": ("National Postal Museum", 1500),
    "NMNHMINSCI": ("National Museum of Natural History", 1000),
    "HMSG": ("Hirshhorn Museum and Sculpture Garden", 500),
    "ACM": ("Anacostia Community Museum", 300),
    "NMAI": ("National Museum of the American Indian", 300),
    "NMAfA": ("National Museum of African Art", 300),
}
NOT_MAKERS = ("Sitter", "Taxon", "Subject of", "Depicts", "Collector", "Site Name", "Expedition")
# Where each museum puts its curators' text, best first. Other notes are catalogue housekeeping.
SUMMARY_LABELS = ("Luce Center Label", "Summary", "Description (Brief)", "Brief Description", "Description",
                  "Exhibition Label", "Gallery Label", "Long Description", "Caption")


class SmithsonianConnector(Connector):
    source = "smithsonian"
    rps = 1
    page_size = 500

    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self._seen: set[tuple[str, str]] = set()

    def headers(self) -> dict[str, str]:
        key = os.getenv("SMITHSONIAN_API_KEY")
        if not key:
            raise Fatal("set SMITHSONIAN_API_KEY in .env (free: https://api.data.gov/signup)")
        # A header, not a query parameter, so the key never shows up in a logged URL.
        return {**super().headers(), "X-Api-Key": key}

    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        """The cursor is "<museum>:<records done>"."""
        codes = list(MUSEUMS)
        code, done = cursor.split(":") if cursor else (codes[0], "0")
        start, cap = int(done), MUSEUMS[code][1]
        data = await self.http.get_json(API, {
            "q": f'online_media_type:"Images" AND media_usage:"CC0" AND unit_code:{code}',
            "start": start,
            "rows": min(size, cap - start),
        })
        rows, total = data["response"]["rows"], data["response"]["rowCount"]
        end = start + len(rows)
        if rows and end < min(cap, total):
            return Page(rows, f"{code}:{end}")
        later = codes[codes.index(code) + 1:]
        return Page(rows, f"{later[0]}:0" if later else None)

    def normalize(self, row: dict) -> ContentNode:
        content = row["content"]
        facts, text = content["descriptiveNonRepeating"], content.get("freetext") or {}
        media = (facts.get("online_media") or {}).get("media") or []
        image = next((m for m in media if m.get("type") == "Images" and access(m, "usage") == "CC0"), None)
        if image is None:
            raise Skip("no CC0 image")
        title = (plain(row.get("title")) or "").lstrip("? ")
        if not title or title.lower().startswith("untitled"):
            raise Skip("no title")
        unit = row.get("unitCode") or facts.get("unit_code") or ""
        if (unit, title.lower()) in self._seen:
            raise Skip("repeated title")
        self._seen.add((unit, title.lower()))

        museum = MUSEUMS.get(unit, ("Smithsonian Institution", 0))[0]
        date = known(first(text, "date"))
        maker = maker_name(first(text, "name", skip=NOT_MAKERS))
        medium = first(text, "physicalDescription", only=("Medium", "Materials", "Physical Description"))
        object_type = first(text, "objectType") or ("Mineral or meteorite" if unit == "NMNHMINSCI" else None)
        if object_type:  # "INSTRUMENTS-Engine & Fuel", "jackets (garments)"
            object_type = object_type[0].upper() + (object_type[1:].lower() if object_type.split("-")[0].isupper()
                                                    else object_type[1:])
        return ContentNode(
            source="smithsonian",
            external_id=facts.get("record_ID") or row["id"],
            kind="object",
            title=title,
            # The text is only ours to show when the record itself is CC0, not just its image.
            summary=summary(text) if access(facts, "metadata_usage") == "CC0" else None,
            description=describe_object(object_type, date, maker, medium if medium and len(medium) < 100 else None),
            url=facts.get("record_link") or facts.get("guid") or f"https://www.si.edu/object/{row['id']}",
            media_url=image_url(image),
            license="CC0",
            attribution=museum if museum.startswith("Smithsonian") or "Smithsonian" in museum
            else f"Smithsonian, {museum}",
            meta={
                "date": date,
                "maker": maker,
                "medium": medium,
                "object_type": object_type,
                "museum": museum,
                "unit_code": unit,
                "depicts": [plain(n["content"]) for n in text.get("name", [])
                            if n.get("label") in ("Sitter", "Subject of", "Depicts")][:10],
                "topics": ((content.get("indexedStructured") or {}).get("topic") or [])[:15],
            },
        )

    def describe(self, row: dict) -> str:
        return f"{row.get('unitCode')} {row.get('title') or ''}"[:80]


def access(thing: dict, field: str) -> str | None:
    return (thing.get(field) or {}).get("access")


def first(text: dict, field: str, only: tuple[str, ...] = (), skip: tuple[str, ...] = ()) -> str | None:
    for entry in text.get(field) or []:
        label = entry.get("label")
        if (not only or label in only) and label not in skip and (value := plain(entry.get("content"))):
            return value
    return None


def known(value: str | None) -> str | None:
    """Catalogues spell out what they don't know ("n.d.", "Unidentified"); a card shouldn't."""
    if not value or re.match(r"(n\.?d\.?$|undated|unidentified|unknown)", value, re.IGNORECASE):
        return None
    return value


def maker_name(value: str | None) -> str | None:
    """'Gerrit Willemsz Horst, Dutch, born ca. 1612-died 1652' → 'Gerrit Willemsz Horst'."""
    return known(re.sub(r",\s+(?:[^,\d]+,\s+)?(?:born|active|died|b\.|d\.|ca\.|\d).*$", "", value)) if value else None


def summary(text: dict) -> str | None:
    notes = text.get("notes") or []
    for label in SUMMARY_LABELS:
        for n in notes:
            value = plain(n.get("content")) if n.get("label") == label else None
            if value and len(value) >= 40:  # shorter ones are fragments like "Signed lower left"
                return shorten(value)
    return None


def image_url(image: dict) -> str:
    """Originals run to 10,000 px; the delivery service resizes on request."""
    url = image["content"]
    return f"{url}&max=800" if url.startswith("https://ids.si.edu/ids/deliveryService?") else url
