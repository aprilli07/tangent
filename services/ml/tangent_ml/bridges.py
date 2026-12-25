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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Protocol

import httpx
from psycopg_pool import AsyncConnectionPool

log = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Bump when the prompt changes: rows keep the version they were written with, so the eval (1.9)
# can compare versions and stale bridges can be regenerated selectively.
PROMPT_VERSION = "v2"
PASSAGES_VERSION = "v3"  # the same rules, given passages from the full articles as well (rag/)
MAX_WORDS = 40
LABEL = re.compile(r"\b(concept|passage|source) [AB]\b", re.IGNORECASE)  # the prompt's names, not a reader's

# v1 bridges were usually right but often padded with a second fact unrelated to the link
# (Moon -> Earth: "Earth's liquid outer core generates a magnetosphere"), addressed the reader
# ("you might find ... interesting") and never once answered NO_CONNECTION (0 of 465). v2 asks
# for the link itself, plainly, and makes declining a normal outcome.
SYSTEM_PROMPT = (
    f"Concept B comes right after concept A in a reading trail. In one or two plain sentences (at most "
    f"{MAX_WORDS} words), say how B is connected to A.\n"
    "Rules:\n"
    "- Use only facts stated in the two passages. No outside knowledge: no names, dates, numbers or "
    "claims that are not in them.\n"
    "- Every sentence must be about the link between A and B. Do not add other facts about either one.\n"
    "- Write in the third person. Do not address the reader, ask questions, or use hype.\n"
    "- If the passages do not show a specific link between A and B, reply exactly: NO_CONNECTION. "
    "That is a normal answer, not a failure."
)


@dataclass(frozen=True)
class ConceptText:
    title: str
    summary: str
    url: str
    passages: tuple[str, ...] = ()  # from the full article, about the other topic

    @property
    def source(self) -> str:
        """Everything the writer may use and the judge checks against."""
        return "\n\n".join((self.summary, *self.passages))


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
        f"Concept A: {src.title}\nSource A ({src.url}):\n{src.source}\n\n"
        f"Concept B: {dst.title}\nSource B ({dst.url}):\n{dst.source}"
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


def _body(model: str, messages: list[dict[str, str]], params: dict | None) -> dict:
    body = {"model": model, "messages": messages, "temperature": 0.3, "max_tokens": 160, **(params or {})}
    body["usage"] = {"include": True}  # adds the request's cost to `usage`
    return {k: v for k, v in body.items() if v is not None}  # a None override drops the default


class Budget(Protocol):
    async def check(self) -> None: ...  # raises LlmUnavailable when it is spent
    async def add(self, cost: Decimal | None) -> None: ...


class OpenRouter:
    """Chat completions via OpenRouter, with the request's token usage and cost."""

    def __init__(self, client: httpx.AsyncClient, api_key: str, model: str, max_concurrency: int = 8,
                 budget: Budget | None = None):
        self.client = client
        self.api_key = api_key
        self.model = model
        self.budget = budget
        self._slots = asyncio.Semaphore(max_concurrency)

    async def complete(self, messages: list[dict[str, str]], params: dict | None = None,
                       timeout: float = 30) -> Completion:
        """`params` override the request body (model, max_tokens, response_format, reasoning...)."""
        if not self.api_key:
            raise LlmUnavailable("OPENROUTER_API_KEY is not set (add a Tangent-only key to .env)")
        async with self._slots:
            if self.budget:
                await self.budget.check()
            start = time.perf_counter()
            for attempt in range(3):
                try:
                    resp = await self.client.post(
                        OPENROUTER_URL,
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        json=_body(self.model, messages, params),
                        timeout=timeout,
                    )
                except httpx.ReadTimeout:  # it may have been answered, and charged
                    if self.budget:
                        await self.budget.add(None)
                    raise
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
        if self.budget:
            await self.budget.add(Decimal(str(cost)) if cost is not None else None)
        return Completion(
            text=body["choices"][0]["message"]["content"] or "",
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            cost_usd=Decimal(str(cost)) if cost is not None else None,
            latency_ms=latency_ms,
        )


async def write_bridge(llm: OpenRouter, src: ConceptText, dst: ConceptText) -> tuple[str | None, Completion]:
    """One generation with the current prompt; None text means NO_CONNECTION."""
    completion = await llm.complete(build_messages(src, dst))
    return clean(completion.text), completion


@dataclass(frozen=True)
class Check:
    """What the faithfulness judge (judge.py) said about the stored text, summed over attempts."""
    faithful: bool
    model: str
    notes: dict
    cost_usd: Decimal | None


# (A, B, bridge text) -> verdict with .faithful, .notes() and .cost_usd; see judge.make_checker
Checker = Callable[[ConceptText, ConceptText, str], Awaitable[Any]]
# (A's id, A, B's id, B) -> both with passages from their articles; see rag.store.PassageSearch
Lookup = Callable[[int, ConceptText, int, ConceptText], Awaitable[tuple[ConceptText, ConceptText]]]


class BridgeStore(Protocol):
    async def cached(self, src_id: int, dst_id: int) -> Bridge | None: ...
    async def concepts(self, ids: list[int]) -> dict[int, ConceptText]: ...
    async def save(self, src_id: int, dst_id: int, text: str | None, citations: list[dict], model: str,
                   completion: Completion, check: Check | None = None, version: str = PROMPT_VERSION) -> None: ...
    async def stats(self) -> dict: ...


class BridgeService:
    """Cache-first bridge lookup. Concurrent requests for the same pair share one LLM call."""

    def __init__(self, store: BridgeStore, llm: OpenRouter, checker: Checker | None = None,
                 checker_model: str = "", attempts: int = 2, lookup: Lookup | None = None):
        """With a checker, a bridge is stored only if it passes: up to `attempts` writes, else none."""
        self.store = store
        self.llm = llm
        self.checker = checker
        self.checker_model = checker_model
        self.attempts = attempts
        self.lookup = lookup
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
        text, completion, check, version = await self._write_checked(src_id, src, dst_id, dst)
        citations = [{"title": c.title, "url": c.url} for c in (src, dst)]
        await self.store.save(src_id, dst_id, text, citations, self.llm.model, completion, check, version)
        return Bridge(src_id, dst_id, text, self.llm.model, cached=False)

    async def _write_checked(self, src_id: int, src: ConceptText, dst_id: int,
                             dst: ConceptText) -> tuple[str | None, Completion, Check | None, str]:
        """The first text that passes, or None; and the prompt version of the last try.

        The first try has only the summaries. Later ones also get passages from the full articles: those rescue
        most pairs the summaries fail, and make no difference to the others (evals/bridges/results-3.11.md).
        """
        gen_cost, judge_cost, rejected, version = None, Decimal(0), [], PROMPT_VERSION
        text: str | None = None
        for attempt in range(self.attempts):
            if attempt == 1 and self.lookup:
                src, dst = await self.lookup(src_id, src, dst_id, dst)
                if src.passages or dst.passages:
                    version = PASSAGES_VERSION
            if attempt and text is None and version == PROMPT_VERSION:
                break  # it declined, and there is nothing new to show it
            text, completion = await write_bridge(self.llm, src, dst)
            gen_cost = _add(gen_cost, completion.cost_usd)
            completion = replace(completion, cost_usd=gen_cost)
            if text is None:
                continue
            if LABEL.search(text):
                rejected.append({"text": text, "unsupported_claims": ["calls a topic by its label in the prompt"]})
                continue
            if self.checker is None:
                return text, completion, None, version
            verdict = await self.checker(src, dst, text)
            judge_cost = _add(judge_cost, verdict.cost_usd)
            if verdict.faithful:
                notes = {**verdict.notes(), "rejected": rejected}
                return text, completion, Check(True, self.checker_model, notes, judge_cost), version
            rejected.append({"text": text, "unsupported_claims": verdict.unsupported_claims})
        # nothing passed: store no bridge (shown as none) rather than an unsupported one
        notes = {"unsupported_claims": [], "rejected": rejected}
        check = Check(False, self.checker_model, notes, judge_cost) if rejected and self.checker else None
        return None, completion, check, version

    async def stats(self) -> dict:
        return await self.store.stats()


def _add(a: Decimal | None, b: Decimal | None) -> Decimal | None:
    return None if a is None and b is None else (a or Decimal(0)) + (b or Decimal(0))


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

    async def save(self, src_id, dst_id, text, citations, model, completion, check=None,
                   version=PROMPT_VERSION) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO bridges (src_concept_id, dst_concept_id, text, citations, model, prompt_version,
                                     prompt_tokens, completion_tokens, cost_usd, latency_ms,
                                     faithfulness, judge_model, judge_notes, judge_cost_usd, judged_at)
                VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s::jsonb, %s, CASE WHEN %s THEN now() END)
                ON CONFLICT (src_concept_id, dst_concept_id) DO NOTHING
                """,
                (src_id, dst_id, text, json.dumps(citations), model, version,
                 completion.prompt_tokens, completion.completion_tokens, completion.cost_usd,
                 completion.latency_ms,
                 # faithfulness describes the stored text; a rejected pair stores none, so it stays NULL
                 (1.0 if check.faithful else None) if check else None,
                 check.model if check else None, json.dumps(check.notes) if check else None,
                 check.cost_usd if check else None, check is not None),
            )

    async def stats(self) -> dict:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    """
                    SELECT count(*), count(text), sum(cost_usd), avg(prompt_tokens), avg(completion_tokens),
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms),
                           percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms),
                           sum(judge_cost_usd), count(*) FILTER (WHERE faithfulness = 1),
                           count(*) FILTER (WHERE text IS NOT NULL AND faithfulness IS DISTINCT FROM 1)
                    FROM bridges WHERE prompt_version IS NOT NULL
                    """
                )
            ).fetchone()
        n, with_text, cost, p_tok, c_tok, p50, p95, judge_cost, passed, unchecked = row
        return {
            "bridges": n,
            "none": n - with_text,  # NO_CONNECTION, or no attempt passed the judge
            "shown_judge_passed": passed,
            "shown_unchecked": unchecked,
            "total_cost_usd": float(cost or 0),
            "cost_per_1k_usd": round(float(cost) / n * 1000, 4) if n and cost else None,
            "judge_cost_usd": float(judge_cost or 0),
            "judge_cost_per_1k_usd": round(float(judge_cost) / n * 1000, 4) if n and judge_cost else None,
            "avg_prompt_tokens": round(float(p_tok), 1) if p_tok else None,
            "avg_completion_tokens": round(float(c_tok), 1) if c_tok else None,
            "latency_ms_p50": p50,
            "latency_ms_p95": p95,
        }
