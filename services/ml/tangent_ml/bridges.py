"""'Why this connects' bridge text between two concepts, grounded in their source summaries.

Bridges are generated once per directed (src, dst) pair and cached in the `bridges` table,
so cost scales with the number of distinct edges used, not with users.
"""

from dataclasses import dataclass

import httpx

from .settings import settings

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM_PROMPT = (
    "You write one or two sentences (max 45 words) explaining why a curious reader who just read "
    "about concept A would find concept B interesting next. Use ONLY facts stated in the two source "
    "passages. If the passages do not support a real connection, reply exactly: NO_CONNECTION. "
    "No hype, no questions, no emojis."
)


@dataclass(frozen=True)
class ConceptText:
    title: str
    summary: str
    url: str


def build_messages(src: ConceptText, dst: ConceptText) -> list[dict[str, str]]:
    user = (
        f"Concept A: {src.title}\nSource A ({src.url}):\n{src.summary}\n\n"
        f"Concept B: {dst.title}\nSource B ({dst.url}):\n{dst.summary}"
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


async def generate_bridge(src: ConceptText, dst: ConceptText, client: httpx.AsyncClient) -> str | None:
    """Returns the bridge text, or None when the model finds no grounded connection."""
    if not settings.openrouter_api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set")
    resp = await client.post(
        OPENROUTER_URL,
        headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
        json={"model": settings.llm_model, "messages": build_messages(src, dst), "temperature": 0.3},
        timeout=30,
    )
    resp.raise_for_status()
    text = resp.json()["choices"][0]["message"]["content"].strip()
    return None if text.startswith("NO_CONNECTION") else text
