"""Wikipedia connector: page summaries from the Wikimedia REST API.

Usage:
    uv run python -m tangent_ingest.wikipedia --titles "Silk Road" "Bloom filter" [--dry-run]
"""

import argparse
import asyncio
import os
from urllib.parse import quote

import httpx

from .models import ContentNode

SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
DEFAULT_USER_AGENT = "TangentDev/0.1 (local development; https://github.com/) httpx"


def to_node(payload: dict) -> ContentNode:
    """Normalize a REST summary response into a ContentNode."""
    return ContentNode(
        source="wikipedia",
        external_id=str(payload["pageid"]),
        kind="article",
        title=payload["title"],
        summary=payload.get("extract"),
        description=payload.get("description"),
        url=payload["content_urls"]["desktop"]["page"],
        media_url=(payload.get("thumbnail") or {}).get("source"),
        license="CC BY-SA 4.0",
        attribution=f"Wikipedia contributors, \"{payload['title']}\"",
        qids=[payload["wikibase_item"]] if payload.get("wikibase_item") else [],
    )


async def fetch_summaries(titles: list[str], concurrency: int = 4) -> list[ContentNode]:
    # Wikimedia blocks generic User-Agents. Set WIKIMEDIA_USER_AGENT in .env with your contact info.
    headers = {"User-Agent": os.getenv("WIKIMEDIA_USER_AGENT", DEFAULT_USER_AGENT)}
    sem = asyncio.Semaphore(concurrency)  # be polite to Wikimedia

    async with httpx.AsyncClient(headers=headers, timeout=15, follow_redirects=True) as client:

        async def one(title: str) -> ContentNode | None:
            async with sem:
                resp = await client.get(SUMMARY_URL.format(title=quote(title.replace(" ", "_"), safe="")))
            if resp.status_code == 404:
                print(f"skip (not found): {title}")
                return None
            if resp.status_code == 403:
                raise SystemExit("Wikimedia returned 403: set WIKIMEDIA_USER_AGENT to 'AppName/version (contact)'")
            resp.raise_for_status()
            return to_node(resp.json())

        results = await asyncio.gather(*(one(t) for t in titles))
    return [r for r in results if r is not None]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--titles", nargs="+", required=True)
    parser.add_argument("--dry-run", action="store_true", help="print instead of sending to Kafka")
    args = parser.parse_args()

    nodes = asyncio.run(fetch_summaries(args.titles))
    if args.dry_run:
        for n in nodes:
            print(n.model_dump_json(indent=2))
        return

    from .kafka import ContentProducer

    producer = ContentProducer()
    for n in nodes:
        producer.send(n)
    producer.flush()
    print(f"sent {len(nodes)} nodes to raw.content.wikipedia")


if __name__ == "__main__":
    main()
