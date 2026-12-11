"""LLM judge for bridge faithfulness: is every claim in a bridge supported by the two summaries?

A different model family from the generator, so it doesn't share the generator's blind spots or
favour its own phrasing. Its agreement with human labels is measured in evals/bridges/ before its
verdicts are trusted at scale.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal

from .bridges import ConceptText, OpenRouter

JUDGE_MODEL = "openai/gpt-5-mini"

JUDGE_PROMPT = """\
You check a short explanation of why concept B follows concept A against two source passages.

List every claim in the explanation that the passages do not support. A claim is supported only if a
passage states it or it follows directly from what the passages state. True facts that are not in the
passages count as unsupported (outside knowledge), and so does a wrong description of how A and B relate.
Fair paraphrase and ordinary summary wording are supported: flag added facts, wrong facts and
overstated relationships, not word choice.

Also say whether the explanation actually describes a link between A and B (rather than facts about
each one side by side).

Reply with JSON only:
{"unsupported_claims": ["..."], "faithful": true or false, "explains_link": true or false}
"faithful" is true exactly when "unsupported_claims" is empty."""


@dataclass(frozen=True)
class Verdict:
    faithful: bool
    explains_link: bool
    unsupported_claims: list[str] = field(default_factory=list)
    cost_usd: Decimal | None = None
    raw: str = ""

    def notes(self) -> dict:
        return {"unsupported_claims": self.unsupported_claims, "explains_link": self.explains_link}


def judge_messages(src: ConceptText, dst: ConceptText, bridge: str) -> list[dict[str, str]]:
    user = (
        f"Passage A ({src.title}):\n{src.summary}\n\n"
        f"Passage B ({dst.title}):\n{dst.summary}\n\n"
        f"Explanation:\n{bridge}"
    )
    return [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": user}]


def parse_verdict(text: str) -> tuple[bool, bool, list[str]]:
    """Reads the judge's JSON. Unsupported claims decide faithfulness, whatever the flag says."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"Judge reply has no JSON object: {text[:120]!r}")
    data = json.loads(text[start : end + 1])
    claims = [str(c).strip() for c in data.get("unsupported_claims") or [] if str(c).strip()]
    explains = bool(data.get("explains_link", True))
    return not claims, explains, claims


def make_checker(llm: OpenRouter):
    """The BridgeService checker: judges with this module's model and prompt."""

    async def check(src: ConceptText, dst: ConceptText, bridge: str) -> Verdict:
        return await judge(llm, src, dst, bridge)

    return check


async def judge(llm: OpenRouter, src: ConceptText, dst: ConceptText, bridge: str) -> Verdict:
    completion = await llm.complete(
        judge_messages(src, dst, bridge),
        params={
            "model": JUDGE_MODEL,
            "temperature": None,  # reasoning models only take the default
            "max_tokens": 4000,  # includes reasoning tokens
            "reasoning": {"effort": "low"},
            "response_format": {"type": "json_object"},
        },
        timeout=120,
    )
    faithful, explains, claims = parse_verdict(completion.text)
    return Verdict(faithful, explains, claims, completion.cost_usd, completion.text)
