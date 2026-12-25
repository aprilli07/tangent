from contextlib import asynccontextmanager
from functools import lru_cache

import httpx
from fastapi import FastAPI, HTTPException
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from .bridges import BridgeService, LlmUnavailable, OpenRouter, PostgresBridgeStore, UnknownConcept
from .budget import DailyBudget
from .judge import JUDGE_MODEL, make_checker
from .linker.encoder import load_encoder
from .next_click.serve import NextClick
from .rag.store import PassageSearch
from .ranker.serve import RankerStore, UnknownRanker
from .settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient()
    app.state.pool = AsyncConnectionPool(settings.database_url, min_size=1, max_size=10, open=False)
    await app.state.pool.open(wait=False)
    llm = OpenRouter(app.state.http, settings.openrouter_api_key, settings.llm_model, settings.llm_max_concurrency,
                     DailyBudget(app.state.pool, settings.llm_daily_budget_usd))
    checker = make_checker(llm) if settings.judge_bridges else None
    lookup = PassageSearch(app.state.pool, app.state.http, _encoder).add_passages if settings.bridge_passages else None
    app.state.bridges = BridgeService(PostgresBridgeStore(app.state.pool), llm, checker, JUDGE_MODEL, lookup=lookup)
    app.state.rankers = RankerStore(app.state.pool)
    app.state.next_click = NextClick(app.state.pool)
    yield
    await app.state.pool.close()
    await app.state.http.aclose()


app = FastAPI(title="Tangent ML", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _encoder():
    """The text encoder, or None on the server, whose image has no PyTorch: passages are then found by name."""
    try:
        return load_encoder()
    except ImportError:
        return None


@lru_cache(maxsize=1)
def _embedder():
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as e:  # models extra not installed
        raise HTTPException(503, "Embeddings need `uv sync --extra models`") from e
    return SentenceTransformer(settings.embedding_model)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=256)


@app.post("/embed")
def embed(req: EmbedRequest) -> dict[str, list[list[float]]]:
    vectors = _embedder().encode(req.texts, normalize_embeddings=True)
    return {"vectors": vectors.tolist()}


class BridgeOut(BaseModel):
    src_id: int
    dst_id: int
    status: str  # ready | none (the summaries don't support a connection)
    text: str | None
    model: str
    cached: bool


@app.get("/bridges/{src_id}/{dst_id}")
async def bridge(src_id: int, dst_id: int) -> BridgeOut:
    """The bridge from src to dst: from the cache, or generated now (one LLM call, ~1 s)."""
    try:
        b = await app.state.bridges.get(src_id, dst_id)
    except UnknownConcept as e:
        raise HTTPException(404, str(e)) from e
    except LlmUnavailable as e:
        raise HTTPException(503, str(e)) from e
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Bridge generation failed: {e}") from e
    return BridgeOut(src_id=b.src_id, dst_id=b.dst_id, status=b.status, text=b.text, model=b.model,
                     cached=b.cached)


class Pair(BaseModel):
    src_id: int
    dst_id: int


class PrefetchRequest(BaseModel):
    pairs: list[Pair] = Field(min_length=1, max_length=50)


@app.post("/bridges/prefetch", status_code=202)
async def prefetch(req: PrefetchRequest) -> dict[str, int]:
    """Starts generating bridges in the background and returns at once (the API calls this per trail)."""
    return {"scheduled": app.state.bridges.prefetch([(p.src_id, p.dst_id) for p in req.pairs])}


class RankRequest(BaseModel):
    model: int
    rows: list[dict[str, float]] = Field(min_length=1, max_length=1000)


@app.post("/rank")
async def rank(req: RankRequest) -> dict[str, list[float]]:
    """How much a reader is expected to want each trail, higher first; `rows` are the trails' features."""
    try:
        return {"scores": await app.state.rankers.score(req.model, req.rows)}
    except UnknownRanker as e:
        raise HTTPException(404, str(e)) from e


class Around(BaseModel):
    source: int
    candidates: list[int] = Field(min_length=1, max_length=50)


class NextClicksRequest(BaseModel):
    lists: list[Around] = Field(min_length=1, max_length=20)


@app.post("/next-clicks")
async def next_clicks(req: NextClicksRequest) -> dict[str, list[Around]]:
    """The candidates around each topic, the ones readers would most likely click next first."""
    ordered = await app.state.next_click.order({a.source: a.candidates for a in req.lists})
    return {"lists": [Around(source=s, candidates=c) for s, c in ordered.items()]}


@app.get("/bridges/stats")
async def bridge_stats() -> dict:
    """Cost per 1K bridges, token averages and LLM latency over every generated bridge."""
    return await app.state.bridges.stats()
