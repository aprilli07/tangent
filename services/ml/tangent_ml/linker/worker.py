"""Link content as it arrives: raw.content.* → content.linked (task 2.5).

Reads every source topic except Wikipedia's (an article is its own concept), links each batch of
items and produces one message per item, keyed like the input, then commits the input offsets: a
crash re-links at most one batch, and storing a link twice changes nothing. An item about no concept
still gets a message, with no links, so earlier links are cleared when an item is re-linked.

    uv run --extra models python -m tangent_ml.linker [--until-idle 30] [--from-start]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from dataclasses import dataclass, field

import httpx
import psycopg

from ..settings import settings
from .link import MAX_LINKS, Decision, Item, decide, item_from_node

LINKER_VERSION = "2.6-v3"
BATCH = 256


@dataclass
class Stats:
    items: int = 0
    linked: int = 0
    links: int = 0
    ambiguous: int = 0  # items with no link but candidates close below the bar
    bad: int = 0
    methods: Counter = field(default_factory=Counter)
    started: float = field(default_factory=time.monotonic)

    def add(self, decision: Decision) -> None:
        self.items += 1
        self.linked += bool(decision.links)
        self.links += len(decision.links)
        self.ambiguous += bool(decision.ambiguous) and not decision.links
        self.methods.update(link.method for link in decision.links)

    def line(self) -> str:
        rate = self.items / max(time.monotonic() - self.started, 1e-9)
        return (f"linked {self.items:,} items ({rate:.0f}/s): {self.linked / max(self.items, 1):.0%} with a link, "
                f"{self.links / max(self.items, 1):.2f} links each, {self.ambiguous:,} unsure, {self.bad} unreadable; "
                + ", ".join(f"{m} {n:,}" for m, n in self.methods.most_common()))


def output(item: Item, decision: Decision) -> dict:
    return {
        "source": item.source,
        "external_id": item.external_id,
        "links": [{"concept_id": link.concept_id, "confidence": link.confidence, "method": link.method,
                   "similarity": link.similarity} for link in decision.links],
        "unsure": [{"concept_id": link.concept_id, "similarity": link.similarity} for link in decision.ambiguous],
        "linker": LINKER_VERSION,
    }


def link_batch(values: list[bytes], index, encode, llm=None, stats: Stats | None = None,
               branding: dict | None = None) -> list[tuple[str, dict]]:
    """Kafka message values → (key, output message) per readable item."""
    stats = stats or Stats()
    items = []
    for value in values:
        try:
            node = json.loads(value)
            if node.get("source") != "wikipedia":
                item = item_from_node(node)
                item.branding = (branding or {}).get(item.publisher, set())
                items.append(item)
        except (ValueError, KeyError, TypeError):
            stats.bad += 1
    if not items:
        return []
    vectors = encode([i.embedding_text() for i in items])
    decisions = [decide(item, v, index) for item, v in zip(items, vectors)]
    if llm is not None:
        _loop().run_until_complete(ask_llm(llm, items, decisions))
    out = []
    for item, decision in zip(items, decisions):
        stats.add(decision)
        out.append((f"{item.source}:{item.external_id}", output(item, decision)))
    return out


_LOOP: asyncio.AbstractEventLoop | None = None


def _loop() -> asyncio.AbstractEventLoop:
    """One event loop for the whole run: the LLM's HTTP client belongs to the loop it first ran on."""
    global _LOOP
    if _LOOP is None:
        _LOOP = asyncio.new_event_loop()
    return _LOOP


async def ask_llm(llm, items: list[Item], decisions: list[Decision]) -> None:
    """Add the near misses the LLM says the item is about, up to MAX_LINKS links in all."""
    unsure = [(i, d) for i, d in zip(items, decisions) if d.ambiguous and len(d.links) < MAX_LINKS]
    answers = await asyncio.gather(*(llm.choose(i, d.ambiguous) for i, d in unsure))
    for (_, d), answer in zip(unsure, answers):
        d.links.extend(answer[: MAX_LINKS - len(d.links)])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--until-idle", type=float, help="stop after this many seconds with no new messages")
    p.add_argument("--from-start", action="store_true", help="re-link everything (a new consumer group run)")
    args = p.parse_args()

    from confluent_kafka import Consumer, Producer

    from . import branding as branding_mod
    from . import index as index_mod
    from .encoder import load_encoder

    with psycopg.connect(settings.database_url) as conn:
        index = index_mod.load(conn)
        branding = branding_mod.load(conn, index)
        descriptions = dict(conn.execute(
            "SELECT id, short_description FROM concepts WHERE excluded_reason IS NULL").fetchall()) \
            if settings.linker_llm else {}
    encode = load_encoder()
    llm = None
    if settings.linker_llm:
        from ..bridges import OpenRouter
        from .llm import LlmLinker
        llm = LlmLinker(OpenRouter(httpx.AsyncClient(), settings.openrouter_api_key, settings.llm_model, 8),
                        descriptions)
    print(f"linker: {len(index.ids):,} concepts, {len(index.by_name):,} names; LLM {'on' if llm else 'off'}")

    group = "tangent-linker" + (f"-{int(time.time())}" if args.from_start else "")
    consumer = Consumer({"bootstrap.servers": settings.kafka_bootstrap, "group.id": group,
                         "auto.offset.reset": "earliest", "enable.auto.commit": False})
    producer = Producer({"bootstrap.servers": settings.kafka_bootstrap, "enable.idempotence": True, "acks": "all"})
    consumer.subscribe(settings.linker_topics.split(","))
    stats, idle_since, last_log = Stats(), time.monotonic(), 0.0
    try:
        while True:
            messages = [m for m in consumer.consume(BATCH, timeout=1.0) if not m.error()]
            if not messages:
                if args.until_idle and time.monotonic() - idle_since > args.until_idle:
                    break
                continue
            idle_since = time.monotonic()
            for key, message in link_batch([m.value() for m in messages], index, encode, llm, stats, branding):
                producer.produce(settings.linker_output, key=key, value=json.dumps(message))
            if producer.flush(60) > 0:
                raise SystemExit("Kafka did not acknowledge every link; offsets not committed, restart to retry")
            consumer.commit(asynchronous=False)
            if time.monotonic() - last_log > 10:
                print(stats.line() + (f"; LLM {llm.calls:,} calls ${llm.cost:.4f}" if llm else ""), flush=True)
                last_log = time.monotonic()
    except KeyboardInterrupt:
        pass
    finally:
        consumer.close()
        print(stats.line())


if __name__ == "__main__":
    main()
