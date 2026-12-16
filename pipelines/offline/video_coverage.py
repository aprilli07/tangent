"""How many of the most-read concepts have a YouTube video (PLAN task 2.4).

A quick check before the entity linker (2.5) exists: a concept counts as covered when a video's
title contains the concept's title as a whole phrase. "Dune (2021 film)" must also have "film",
"movie", "trailer" or the year near it, as the bare word is often something else. It links nothing.

    uv run python video_coverage.py [--top 2000]
"""

from __future__ import annotations

import argparse
import re
import unicodedata
from collections import defaultdict

import psycopg

FILM_WORDS = {"film", "movie", "trailer", "teaser", "scene", "clip"}


def words(text: str) -> tuple[str, ...]:
    """Lower-case words without accents or possessives: "Beyoncé's" → ("beyonce",)."""
    text = unicodedata.normalize("NFKD", text.replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return tuple(re.findall(r"[a-z0-9]+", re.sub(r"'s\b", "", text)))


def split_title(title: str) -> tuple[tuple[str, ...], set[str]]:
    """"Dune (2021 film)" → (("dune",), {"2021", "film"})."""
    m = re.fullmatch(r"(.+?) \((.+)\)", title)
    return (words(m[1]), set(words(m[2]))) if m else (words(title), set())


def supports(qualifier: set[str], found: set[str]) -> bool:
    wanted = qualifier | (FILM_WORDS if "film" in qualifier else set())
    return not qualifier or bool(wanted & found)


def match(concepts: list[str], videos: list[str]) -> dict[str, list[str]]:
    """Concept title → titles of the videos that name it."""
    by_phrase: dict[tuple[str, ...], list[tuple[str, set[str]]]] = defaultdict(list)
    for title in concepts:
        phrase, qualifier = split_title(title)
        if phrase:
            by_phrase[phrase].append((title, qualifier))
    longest = max(map(len, by_phrase), default=0)
    out: dict[str, list[str]] = defaultdict(list)
    for video in videos:
        w = words(video)
        phrases = {w[i:i + n] for n in range(1, longest + 1) for i in range(len(w) - n + 1)}
        for phrase in phrases & by_phrase.keys():
            for title, qualifier in by_phrase[phrase]:
                if supports(qualifier, set(w) - set(phrase)):
                    out[title].append(video)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--top", type=int, default=2000)
    parser.add_argument("--dsn", default="host=localhost port=5432 dbname=tangent user=tangent password=tangent")
    args = parser.parse_args()
    with psycopg.connect(args.dsn) as db:
        concepts = [r[0] for r in db.execute(
            "SELECT title FROM concepts WHERE excluded_reason IS NULL AND NOT suspected_bot_traffic "
            "ORDER BY pageviews_30d DESC LIMIT %s", (args.top,))]
        videos = [r[0] for r in db.execute("SELECT title FROM content_items WHERE source = 'youtube' ORDER BY id")]
    found = match(concepts, videos)
    print(f"{len(videos):,} videos; {len(found):,} of the top {len(concepts):,} concepts "
          f"({len(found) / max(len(concepts), 1):.0%}) have at least one, "
          f"{sum(len(v) >= 3 for v in found.values()):,} have three or more")
    for title in concepts[::max(1, len(concepts) // 25)]:
        hits = found.get(title, [])
        print(f"  {title[:38]:38}  {len(hits):4}  {hits[0][:80] if hits else '-'}")


if __name__ == "__main__":
    main()
