"""Graph hygiene: flag concepts that should never appear in search results or trails.

Each concept gets `excluded_reason` set to the first rule it breaks, or NULL. Nothing is deleted
and every run recomputes every concept, so changing a rule and re-running is all it takes to
bring concepts back.

Exclusion rules:
  list         "List of …", "Lists of …", "Index of …": navigation pages, not ideas
  date         years, decades, centuries, "2026 in film", "Deaths in 2026", calendar days
  no_summary   nothing to show on a card (redirects, deleted pages); clears once one arrives

Separately, `suspected_bot_traffic` marks pages whose visits look automated: most arrive with no
referrer and almost nobody clicks onward (Ansel Adams, Hyphen-minus and .xyz got 77-99% of visits
this way). That says the visit count is fake, not that the topic is bad, so those pages stay
usable and only their popularity is distrusted.

Usage:
  uv run python graph_hygiene.py [--dry-run] [--dsn ...]
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from dataclasses import dataclass

LIST = re.compile(r"^(List|Lists|Index) of ")
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE = re.compile(
    r"^(\d{1,4}( (BC|BCE|AD|CE))?"  # 1066, 44 BC
    r"|\d{1,4}0s( (BC|BCE))?"  # 1990s
    r"|\d{1,2}(st|nd|rd|th) (century|millennium)( (BC|BCE))?"  # 21st century
    r"|\d{1,4}( (BC|BCE|AD))? in [A-Z\w].*"  # 2026 in film
    r"|Deaths in .+"
    rf"|({MONTHS}) \d{{1,4}}"  # March 2026, March 15
    r")$"
)

# A page counts as bot traffic when at least this share of its visits have no referrer...
BOT_DIRECT_SHARE = 0.6
# ...and fewer than this share of visits click onward to another article (median is ~32%).
BOT_MAX_ONWARD = 0.01
# Below this many visits the shares are too noisy to judge.
BOT_MIN_VISITS = 5_000


@dataclass(frozen=True)
class ConceptStats:
    id: int
    title: str
    visits: int | None
    in_direct: int | None
    out_link: int | None
    has_summary: bool


def classify(c: ConceptStats) -> str | None:
    if LIST.match(c.title):
        return "list"
    if DATE.match(c.title):
        return "date"
    if not c.has_summary:
        return "no_summary"
    return None


def looks_like_bot_traffic(c: ConceptStats) -> bool:
    if not c.visits or c.visits < BOT_MIN_VISITS or c.in_direct is None or c.out_link is None:
        return False  # no stats yet, or too few visits to judge
    return c.in_direct / c.visits >= BOT_DIRECT_SHARE and c.out_link / c.visits < BOT_MAX_ONWARD


def run(dsn: str, dry_run: bool) -> Counter:
    import psycopg

    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT id, title, pageviews_30d, in_direct_30d, out_link_30d, summary IS NOT NULL FROM concepts"
        ).fetchall()
        stats = [ConceptStats(*r) for r in rows]
        decisions = [(c.id, classify(c), looks_like_bot_traffic(c)) for c in stats]
        counts = Counter(reason or "kept" for _, reason, _ in decisions)
        counts["(suspected bot traffic, kept usable)"] = sum(bot for _, _, bot in decisions)
        if dry_run:
            return counts
        conn.execute("CREATE TEMP TABLE hygiene (id bigint PRIMARY KEY, reason text, bot boolean) ON COMMIT DROP")
        with conn.cursor().copy("COPY hygiene (id, reason, bot) FROM STDIN") as copy:
            for row in decisions:
                copy.write_row(row)
        conn.execute("""
            UPDATE concepts c SET excluded_reason = h.reason, suspected_bot_traffic = h.bot
            FROM hygiene h WHERE h.id = c.id
              AND (c.excluded_reason IS DISTINCT FROM h.reason OR c.suspected_bot_traffic <> h.bot)
        """)
    return counts


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dsn", default="host=localhost port=5432 dbname=tangent user=tangent password=tangent")
    p.add_argument("--dry-run", action="store_true", help="count what would be excluded, change nothing")
    args = p.parse_args()
    counts = run(args.dsn, args.dry_run)
    total = sum(n for k, n in counts.items() if not k.startswith("("))
    for reason, n in counts.most_common():
        print(f"{reason:<12} {n:>8,}  {n / total:6.2%}")


if __name__ == "__main__":
    main()
