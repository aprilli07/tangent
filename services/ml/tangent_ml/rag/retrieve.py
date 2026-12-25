"""Picks the passages of one article that are about another topic: by meaning, and by its name and words."""

import math
import re
from collections import Counter

import numpy as np

from .articles import Passage, name

# bge was trained with this in front of a search, and nothing in front of what is searched.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
_WORD = re.compile(r"[^\W_]+")
_STOP = frozenset(re.findall(r"\w+", """
    a an and are as at be been by for from has have he her his in into is it its of on or she that the their they
    this to was were which who with not but also one two more most other such than"""))


def query(title: str, summary: str) -> str:
    """What to look for in the other article: the topic's name and what it is."""
    first = re.split(r"(?<=[.!?])\s+(?=[A-Z])", summary.strip(), maxsplit=1)[0]
    return f"{QUERY_PREFIX}{title}. {' '.join(first.split()[:50])}"


def words(text: str) -> list[str]:
    """Lower case, without the commonest words, and with plurals cut so 'paintings' finds 'painting'."""
    found = (w.lower() for w in _WORD.findall(text))
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found if w not in _STOP]


def bm25(wanted: list[str], texts: list[list[str]], k: float = 1.2, b: float = 0.75) -> np.ndarray:
    average = sum(map(len, texts)) / max(len(texts), 1) or 1
    counts = [Counter(t) for t in texts]
    out = np.zeros(len(texts))
    for w in set(wanted):
        having = sum(w in c for c in counts)
        idf = math.log(1 + (len(texts) - having + 0.5) / (having + 0.5))
        for i, c in enumerate(counts):
            if w in c:
                out[i] += idf * c[w] * (k + 1) / (c[w] + k * (1 - b + b * len(texts[i]) / average))
    return out


def by_name(title: str, found: list[Passage]) -> np.ndarray:
    """How well each passage matches the title's words, with more for the whole name."""
    whole = re.compile(rf"(?<!\w){re.escape(name(title))}(?!\w)", re.IGNORECASE)
    score = bm25(words(name(title)), [words(f"{p.heading} {p.text}") for p in found])
    return score * (1 + np.array([bool(whole.search(p.text)) for p in found]))


def fuse(*scores: np.ndarray, k: int = 10) -> np.ndarray:
    """Reciprocal rank fusion. Zero in a list means no match there, so it earns nothing from that list."""
    out = np.zeros(len(scores[0]))
    for s in scores:
        place = np.empty(len(s))
        place[np.argsort(-s, kind="stable")] = np.arange(len(s))
        out += np.where(s > 0, 1 / (k + 1 + place), 0)
    return out


def best(title: str, wanted: np.ndarray, found: list[Passage], vectors: np.ndarray, count: int) -> list[int]:
    """The `count` passages most about `title`, whose query vector is `wanted`; best first."""
    if not found:
        return []
    return np.argsort(-fuse(vectors @ wanted, by_name(title, found)), kind="stable")[:count].tolist()
