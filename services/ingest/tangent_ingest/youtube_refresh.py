"""Checks stored videos with YouTube again before its data turns 30 days old, the most its terms allow.

Asks for the videos by id, 50 per unit of quota, starting with the oldest: far cheaper than listing every
channel again. Changed titles are stored through Kafka like new videos. Videos that are gone, private or no
longer embeddable are deleted. The API doesn't show any that are overdue (MediaRepository).

    python -m tangent_ingest.youtube_refresh            # once; needs the API running to store the results
    python -m tangent_ingest.youtube_refresh --daily    # keeps running; the container docker compose starts
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time
from collections.abc import Iterator

import httpx
import psycopg

from .__main__ import REPO_ENV, load_env
from .connector import Fatal, Http, KafkaSink, Metrics, RateLimiter, Sink, Skip
from .sources.youtube import YouTubeConnector

DUE_DAYS = 20  # ten days left to try again
DAY, RETRY = 24 * 3600, 3600


def due(conn: psycopg.Connection, days: float, limit: int | None) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT external_id FROM content_items WHERE source = 'youtube' AND refreshed_at < now() - %s * interval '1 day' "
        "ORDER BY refreshed_at LIMIT %s", (days, limit))]


def batches(ids: list[str], size: int = 50) -> Iterator[list[str]]:
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


async def refresh(conn: psycopg.Connection, connector: YouTubeConnector, sink: Sink, days: float = DUE_DAYS,
                  limit: int | None = None) -> tuple[int, int]:
    """@return how many were confirmed and how many deleted"""
    kept = deleted = 0
    for ids in batches(due(conn, days, limit)):
        found = await connector.details(ids)
        # Never 50 at once: more likely YouTube's trouble than theirs.
        if not found and len(ids) >= 10:
            raise Fatal(f"YouTube knows none of {len(ids)} videos; nothing deleted")
        nodes = []
        for video in found:
            try:
                nodes.append(connector.normalize(video))
            except Skip:
                pass
        for node in nodes:
            sink.send(node)
        if sink.flush() > 0:
            raise Fatal("Kafka did not take every message")
        gone = sorted(set(ids) - {n.external_id for n in nodes})
        conn.execute("DELETE FROM content_items WHERE source = 'youtube' AND external_id = ANY(%s)", (gone,))
        kept, deleted = kept + len(nodes), deleted + len(gone)
    return kept, deleted


async def once(args: argparse.Namespace) -> None:
    connector = YouTubeConnector(argparse.Namespace(per_channel=0, max_units=args.max_units, only=None))
    dsn = os.getenv("DATABASE_URL", "postgresql://tangent:tangent@localhost:5432/tangent")
    async with httpx.AsyncClient(headers=connector.headers(), timeout=30) as client:
        connector.http = Http(client, RateLimiter(connector.rps), Metrics())
        with psycopg.connect(dsn, autocommit=True) as conn:
            kept, deleted = await refresh(conn, connector, KafkaSink(), args.days, args.limit)
    print(f"youtube: {kept} videos confirmed, {deleted} gone and deleted, {connector.units.used()} units used today",
          flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--daily", action="store_true", help="again every day, and an hour after a failure")
    parser.add_argument("--days", type=float, default=DUE_DAYS, help="check videos not confirmed for this long")
    parser.add_argument("--limit", type=int, help="at most this many videos")
    parser.add_argument("--max-units", type=int, default=8000, help="stop after this many API units a day")
    args = parser.parse_args()
    load_env(REPO_ENV)
    while True:
        try:
            asyncio.run(once(args))
            wait = DAY
        except (Fatal, httpx.HTTPError, psycopg.Error) as e:
            if not args.daily:
                raise SystemExit(f"youtube refresh: {e}") from None
            print(f"youtube refresh: {e}; trying again in an hour", flush=True)
            wait = RETRY
        if not args.daily:
            return
        time.sleep(wait)


if __name__ == "__main__":
    main()
