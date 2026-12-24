"""What the ranker knows about a pair of topics. The same code runs in training and in the service.

Nothing here comes from clicks between articles: those are what it has to predict. How many people arrive
at an article directly (`direct`) is counted apart from them.
"""

import math
import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import cached_property

NAMES = [
    "similarity",
    "similarity_gap",  # how much closer the source's closest candidate is
    "direct",  # log10 of direct arrivals at the candidate
    "direct_ratio",  # and compared with the source's
    "same_category",
    "in_source",  # the source's summary mentions the candidate
    "in_candidate",  # the candidate's summary mentions the source
    "shared_words",  # share of the shorter title's words that both titles have
    "fact_to",  # Wikidata facts from the source to the candidate
    "fact_from",
    "summary_length",
]

WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Topic:
    title: str
    summary: str
    category: str | None
    direct: int

    @cached_property
    def name(self) -> str:
        """Without what's in brackets: "Python (programming language)" is mentioned as "Python"."""
        return re.sub(r"\s*\([^)]*\)$", "", self.title).lower()

    @cached_property
    def words(self) -> frozenset[str]:
        return frozenset(WORD.findall(self.name))

    @cached_property
    def text(self) -> str:
        """Lower case, only words, with a space on both sides, so whole names can be looked up in it."""
        return f" {' '.join(WORD.findall(self.summary.lower()))} "

    def mentions(self, other: "Topic") -> bool:
        name = " ".join(WORD.findall(other.name))
        return bool(name) and f" {name} " in self.text


def pair(source: Topic, candidate: Topic, similarity: float, closest: float, facts_to: int, facts_from: int) -> list[float]:
    shorter = min(len(source.words), len(candidate.words))
    return [
        similarity,
        closest - similarity,
        math.log10(1 + candidate.direct),
        math.log10((1 + candidate.direct) / (1 + source.direct)),
        float(source.category is not None and source.category == candidate.category),
        float(source.mentions(candidate)),
        float(candidate.mentions(source)),
        len(source.words & candidate.words) / shorter if shorter else 0.0,
        facts_to,
        facts_from,
        len(candidate.summary),
    ]


def rows(source: Topic, candidates: Collection[tuple[Topic, float, int, int]]) -> list[list[float]]:
    """One row per candidate: (topic, similarity, facts from the source to it, facts from it to the source)."""
    closest = max((c[1] for c in candidates), default=0.0)
    return [pair(source, topic, similarity, closest, to, back) for topic, similarity, to, back in candidates]
