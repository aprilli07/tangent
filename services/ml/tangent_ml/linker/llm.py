"""Ask an LLM about items whose best candidates fell just short of the bar (off unless LINKER_LLM=true).

One short request per item, listing at most three candidate concepts; the model answers with the
numbers of those the item is about. Each answer costs about $0.00003 with the default model.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

from ..bridges import OpenRouter
from .link import Item, Link

PROMPT = """Which of these Wikipedia topics is the item below mainly about? A passing mention does not count.
Answer with JSON only: {{"about": [numbers]}}, an empty list if none.

Item: {item}

Topics:
{topics}"""


def prompt(item: Item, candidates: list[Link], descriptions: dict[int, str | None]) -> str:
    opening = re.sub(r"https?://\S+", "", item.text or "")[:400]
    text = ". ".join(p for p in (item.title, item.description, " ".join(opening.split())) if p)
    topics = "\n".join(f"{i}. {c.title}" + (f" ({descriptions[c.concept_id]})" if descriptions.get(c.concept_id)
                                            else "") for i, c in enumerate(candidates, 1))
    return PROMPT.format(item=text, topics=topics)


def parse(text: str, candidates: list[Link]) -> list[Link]:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        picked = json.loads(m[0])["about"] if m else []
    except (ValueError, KeyError, TypeError):
        return []
    return [Link(c.concept_id, c.title, 0.5, "llm", c.similarity)
            for i, c in enumerate(candidates, 1) if i in picked or str(i) in picked]


class LlmLinker:
    def __init__(self, llm: OpenRouter, descriptions: dict[int, str | None]):
        self.llm, self.descriptions = llm, descriptions
        self.calls, self.cost = 0, Decimal(0)

    async def choose(self, item: Item, candidates: list[Link]) -> list[Link]:
        if not candidates:
            return []
        reply = await self.llm.complete([{"role": "user", "content": prompt(item, candidates, self.descriptions)}],
                                        {"temperature": 0, "max_tokens": 30})
        self.calls += 1
        self.cost += reply.cost_usd or 0
        return parse(reply.text, candidates)
