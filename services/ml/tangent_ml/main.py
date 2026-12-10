from contextlib import asynccontextmanager
from functools import lru_cache

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .bridges import ConceptText, generate_bridge
from .settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient()
    yield
    await app.state.http.aclose()


app = FastAPI(title="Tangent ML", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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


class BridgeRequest(BaseModel):
    src: ConceptText
    dst: ConceptText


@app.post("/bridges")
async def bridge(req: BridgeRequest) -> dict[str, str | None]:
    try:
        text = await generate_bridge(req.src, req.dst, app.state.http)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    return {"text": text, "model": settings.llm_model}
