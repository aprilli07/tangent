"""'Why this connects' bridge text between two concepts, grounded in their source summaries.

Bridges are generated once per directed (src, dst) pair and cached in the `bridges` table, so cost
scales with the number of distinct edges used, not with users. A pair the model can't connect
from the two summaries is cached too (text NULL), so it isn't asked again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

import httpx
from psycopg_pool import AsyncConnectionPool

log = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Bump when the prompt changes: rows keep the version they were written with, so the eval (1.9)
# can compare versions and stale bridges can be regenerated selectively.
PROMPT_VERSION = "v1"
MAX_WORDS = 45

SYSTEM_PROMPT = (
    f"You write one or two sentences (max {MAX_WORDS} words) explaining why a curious reader who just "
    "read about concept A would find concept B interesting next. Use ONLY facts stated in the two "
    "source passages. If the passages do not support a real connection, reply exactly: NO_CONNECTION. "
    "No hype, no questions, no emojis."
)


@dataclass(frozen=True)
class ConceptText:
    title: str
    summary: str
    url: str


@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: Decimal | None
    latency_ms: int = 0  # the HTTP round trip(s) only, not time spent waiting for a free slot


@dataclass(frozen=True)
class Bridge:
    src_id: int
    dst_id: int
    text: str | None  # None: the summaries don't support a connection
    model: str
    cached: bool

    @property
    def status(self) -> str:
        return "ready" if self.text else "none"


class UnknownConcept(LookupError):
    pass


class LlmUnavailable(RuntimeError):
    pass


def build_messages(src: ConceptText, dst: ConceptText) -> list[dict[str, str]]:
    user = (
        f"Concept A: {src.title}\nSource A ({src.url}):\n{src.summary}\n\n"
        f"Concept B: {dst.title}\nSource B ({dst.url}):\n{dst.summary}"
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def clean(text: str) -> str | None:
    """The model's reply as card text, or None for NO_CONNECTION / empty replies."""
    text = text.strip()
    if len(text) > 1 and text[0] in '"“' and text[-1] in '"”' and text.count('"') + text.count("“") <= 2:
        text = text[1:-1].strip()  # the whole reply wrapped in quotes; a quoted title inside stays intact
    if not text or text.upper().startswith("NO_CONNECTION"):
        return None
    text = re.sub(r"(\*{1,2}|_{1,2})(\S[^*_]*?\S|\S)\1", r"\2", text)  # markdown *emphasis* -> plain
    text = re.sub(r"\s+", " ", text)
    words = text.split(" ")
    if len(words) > MAX_WORDS + 10:  # far over budget: cut at the last sentence that fits
        cut = " ".join(words[: MAX_WORDS + 10])
        end = max(cut.rfind(". "), cut.rfind("! "))
        text = cut[: end + 1] if end > 0 else cut + "…"
    return text


def wikipedia_url(title: str) -> str:
    return "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")


class OpenRouter:
    """Chat completions via OpenRouter, with the request's token usage and cost."""

    def __init__(self, client: httpx.AsyncClient, api_key: str, model: str, max_concurrency: int = 8):
        self.client = client
        self.api_key = api_key
        self.model = model
        self._slots = asyncio.Semaphore(max_concurrency)

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        if not self.api_key:
            raise LlmUnavailable("OPENROUTER_API_KEY is not set (add a Tangent-only key to .env)")
        async with self._slots:
            start = time.perf_counter()
            for attempt in range(3):
                resp = await self.client.post(
                    OPENROUTER_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": messages,
                        "temperature": 0.3,
                        "max_tokens": 160,
                        "usage": {"include": True},  # adds the request's cost to `usage`
                    },
                    timeout=30,
                )
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                    await asyncio.sleep(2**attempt)
                    continue
                if resp.status_code in (401, 402, 403):
                    # bad key, or the key's spending cap is reached: retrying won't help
                    raise LlmUnavailable(f"OpenRouter refused the request ({resp.status_code})")
                resp.raise_for_status()
                break
            latency_ms = int((time.perf_counter() - start) * 1000)
        body = resp.json()
        usage = body.get("usage") or {}
        cost = usage.get("cost")
        return Completion(
            text=body["choices"][0]["message"]["content"] or "",
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            cost_usd=Decimal(str(cost)) if cost is not None else None,
            latency_ms=latency_ms,
        )


class BridgeStore(Protocol):
    async def cached(self, src_id: int, dst_id: int) -> Bridge | None: ...
    async def concepts(self, ids: list[int]) -> dict[int, ConceptText]: ...
    async def save(self, src_id: int, dst_id: int, text: str | None, citations: list[dict], model: str,
                   completion: Completion) -> None: ...
    async def stats(self) -> dict: ...


class BridgeService:
    """Cache-first bridge lookup. Concurrent requests for the same pair share one LLM call."""

    def __init__(self, store: BridgeStore, llm: OpenRouter):
        self.store = store
        self.llm = llm
        self._in_flight: dict[tuple[int, int], asyncio.Task[Bridge]] = {}

    async def get(self, src_id: int, dst_id: int) -> Bridge:
        cached = await self.store.cached(src_id, dst_id)
        if cached:
            return cached
        key = (src_id, dst_id)
        task = self._in_flight.get(key)
        if task is None:
            task = self._start(key)
        return await asyncio.shield(task)  # a client hanging up doesn't cancel the shared call

    def prefetch(self, pairs: list[tuple[int, int]]) -> int:
        """Starts generation for pairs in the background; returns how many were scheduled."""
        scheduled = 0
        for pair in dict.fromkeys(pairs):  # dedupe, keep order
            if pair not in self._in_flight:
                self._start(pair)
                scheduled += 1
        return scheduled

    def _start(self, pair: tuple[int, int]) -> asyncio.Task[Bridge]:
        task = asyncio.create_task(self._generate(*pair))
        self._in_flight[pair] = task
        task.add_done_callback(lambda t: self._finished(pair, t))
        return task

    def _finished(self, pair: tuple[int, int], task: asyncio.Task[Bridge]) -> None:
        self._in_flight.pop(pair, None)
        if not task.cancelled() and (e := task.exception()) is not None:
            log.warning("bridge %s -> %s failed: %s", pair[0], pair[1], e)

    async def _generate(self, src_id: int, dst_id: int) -> Bridge:
        cached = await self.store.cached(src_id, dst_id)  # it may have been written meanwhile
        if cached:
            return cached
        found = await self.store.concepts([src_id, dst_id])
        missing = [i for i in (src_id, dst_id) if i not in found]
        if missing:
            raise UnknownConcept(f"No usable concept with a summary: {missing}")
        src, dst = found[src_id], found[dst_id]
        completion = await self.llm.complete(build_messages(src, dst))
        text = clean(completion.text)
        citations = [{"title": c.title, "url": c.url} for c in (src, dst)]
        await self.store.save(src_id, dst_id, text, citations, self.llm.model, completion)
        return Bridge(src_id, dst_id, text, self.llm.model, cached=False)

    async def stats(self) -> dict:
        return await self.store.stats()


class PostgresBridgeStore:
    def __init__(self, pool: AsyncConnectionPool):
        self.pool = pool

    async def cached(self, src_id: int, dst_id: int) -> Bridge | None:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT text, model FROM bridges WHERE src_concept_id = %s AND dst_concept_id = %s",
                    (src_id, dst_id),
                )
            ).fetchone()
        return Bridge(src_id, dst_id, row[0], row[1], cached=True) if row else None

    async def concepts(self, ids: list[int]) -> dict[int, ConceptText]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT id, title, summary FROM concepts "
                    "WHERE id = ANY(%s) AND summary IS NOT NULL AND excluded_reason IS NULL",
                    (ids,),
                )
            ).fetchall()
        return {r[0]: ConceptText(r[1], r[2], wikipedia_url(r[1])) for r in rows}

    async def save(self, src_id, dst_id, text, citations, model, completion) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO bridges (src_concept_id, dst_concept_id, text, citations, model, prompt_version,
                                     prompt_tokens, completion_tokens, cost_usd, latency_ms)
                VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (src_concept_id, dst_concept_id) DO NOTHING
                """,
                (src_id, dst_id, text, json.dumps(citations), model, PROMPT_VERSION,
                 completion.prompt_tokens, completion.completion_tokens, completion.cost_usd,
                 completion.latency_ms),
            )

    async def stats(self) -> dict:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    """
                    SELECT count(*), count(text), sum(cost_usd), avg(prompt_tokens), avg(completion_tokens),
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms),
                           percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
                    FROM bridges WHERE prompt_version IS NOT NULL
                    """
                )
            ).fetchone()
        n, with_text, cost, p_tok, c_tok, p50, p95 = row
        return {
            "bridges": n,
            "no_connection": n - with_text,
            "total_cost_usd": float(cost or 0),
            "cost_per_1k_usd": round(float(cost) / n * 1000, 4) if n and cost else None,
            "avg_prompt_tokens": round(float(p_tok), 1) if p_tok else None,
            "avg_completion_tokens": round(float(c_tok), 1) if c_tok else None,
            "latency_ms_p50": p50,
            "latency_ms_p95": p95,
        }
