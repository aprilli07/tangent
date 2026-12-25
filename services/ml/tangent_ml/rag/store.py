"""Looks up the passages for a bridge: articles from Wikipedia the first time, from Postgres after that."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from functools import cache

import httpx
import numpy as np
from psycopg_pool import AsyncConnectionPool

from ..bridges import ConceptText
from ..linker.encoder import Encoder
from . import articles
from .articles import Passage
from .retrieve import best, by_name, query

log = logging.getLogger(__name__)

EACH = 3  # passages per article
PAUSE = 900  # seconds without asking Wikipedia after it refused, unless it says how long


class Refused(RuntimeError):
    """Wikipedia told us to stop for now."""


def is_repeat(passage: str, summary: str) -> bool:
    """Whether the summary already says this: it is the article's introduction, sometimes cut short."""
    new = set(passage.lower().split())
    return len(new & set(summary.lower().split())) > 0.8 * len(new)


class PassageSearch:
    def __init__(self, pool: AsyncConnectionPool, http: httpx.AsyncClient,
                 load_encoder: Callable[[], Encoder | None] = lambda: None):
        self._pool = pool
        self._http = http
        self._load_encoder = cache(load_encoder)  # not before it is needed: it is slow and large
        self._slots = asyncio.Semaphore(2)
        self._encoding = asyncio.Lock()
        self._loading: dict[int, asyncio.Lock] = {}
        self._quiet_until = 0.0

    async def add_passages(self, a_id: int, a: ConceptText, b_id: int, b: ConceptText) -> tuple[ConceptText, ConceptText]:
        """Both topics with what their articles say about each other. As they were if that can't be looked up."""
        try:
            in_a, in_b = await asyncio.gather(self._article(a_id, a.title), self._article(b_id, b.title))
            wanted = await self._vectors([query(b.title, b.summary), query(a.title, a.summary)])
            return (replace(a, passages=self._pick(b.title, wanted, 0, a.summary, *in_a)),
                    replace(b, passages=self._pick(a.title, wanted, 1, b.summary, *in_b)))
        except (httpx.HTTPError, Refused) as e:
            log.warning("No passages for %s -> %s, using the summaries: %s", a.title, b.title, e)
            return a, b

    @staticmethod
    def _pick(title: str, wanted: np.ndarray | None, i: int, summary: str, found: list[Passage],
              vectors: np.ndarray | None) -> tuple[str, ...]:
        keep = [n for n, p in enumerate(found) if not is_repeat(p.text, summary)]
        found = [found[n] for n in keep]
        if not found:
            return ()
        if wanted is None or vectors is None:
            scores = by_name(title, found)
            chosen = [n for n in np.argsort(-scores, kind="stable")[:EACH].tolist() if scores[n] > 0]
        else:
            chosen = best(title, wanted[i], found, vectors[keep], EACH)
        return tuple(f"{found[n].heading}: {found[n].text}" if found[n].heading else found[n].text for n in chosen)

    async def _vectors(self, texts: list[str]) -> np.ndarray | None:
        async with self._encoding:  # one at a time: it uses all the cores there are
            encode = await asyncio.to_thread(self._load_encoder)
            return await asyncio.to_thread(encode, texts) if encode else None

    async def _article(self, concept_id: int, title: str) -> tuple[list[Passage], np.ndarray | None]:
        async with self._loading.setdefault(concept_id, asyncio.Lock()):  # a trail needs each article twice
            found, vectors = await self._stored(concept_id)
            if found is None:
                found = await self._fetch(title)
                vectors = await self._embed(title, found)
                await self._save(concept_id, found, vectors)
            elif found and vectors is None:  # stored where there was no encoder
                vectors = await self._embed(title, found)
                if vectors is not None:
                    await self._save(concept_id, found, vectors)
            return found, vectors

    async def _embed(self, title: str, found: list[Passage]) -> np.ndarray | None:
        return await self._vectors([f"{title}. {p.heading}. {p.text}" for p in found]) if found else None

    async def _fetch(self, title: str) -> list[Passage]:
        async with self._slots:
            if time.monotonic() < self._quiet_until:
                raise Refused("Wikipedia asked us to wait")
            try:
                found = await articles.fetch(self._http, title)
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (403, 429):
                    after = e.response.headers.get("retry-after", "")
                    self._quiet_until = time.monotonic() + (int(after) if after.isdigit() else PAUSE)
                raise
            await asyncio.sleep(0.5)  # with two slots: under 4 requests a second
            return found

    async def _stored(self, concept_id: int) -> tuple[list[Passage] | None, np.ndarray | None]:
        async with self._pool.connection() as conn:
            if not await (await conn.execute("SELECT 1 FROM articles WHERE concept_id = %s", (concept_id,))).fetchone():
                return None, None
            rows = await (await conn.execute(
                "SELECT heading, text, embedding::real[] FROM article_passages WHERE concept_id = %s ORDER BY position",
                (concept_id,))).fetchall()
        whole = rows and all(r[2] is not None for r in rows)
        return [Passage(r[0], r[1]) for r in rows], np.array([r[2] for r in rows], dtype=np.float32) if whole else None

    async def _save(self, concept_id: int, found: list[Passage], vectors: np.ndarray | None) -> None:
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute("DELETE FROM articles WHERE concept_id = %s", (concept_id,))
            await conn.execute("INSERT INTO articles (concept_id) VALUES (%s)", (concept_id,))
            async with conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO article_passages VALUES (%s, %s, %s, %s, %s::real[]::vector)",
                    [(concept_id, i, p.heading, p.text, None if vectors is None else vectors[i].tolist())
                     for i, p in enumerate(found)])
