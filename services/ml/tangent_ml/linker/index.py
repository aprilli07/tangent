"""Every usable concept in memory: names to look up and embeddings to compare against."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MAX_PHRASE_WORDS = 8
CACHE_DIR = Path(__file__).resolve().parents[2] / ".state"


def words(text: str) -> tuple[str, ...]:
    """Lower-case words without accents or possessives: "Beyoncé's Tour" → ("beyonce", "tour")."""
    text = unicodedata.normalize("NFKD", text.replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return tuple(re.findall(r"[a-z0-9]+", re.sub(r"'s\b", "", text)))


def singulars(word: str) -> list[str]:
    """Likely singulars of an English plural: "ciliates" → ["ciliate"], "studies" → ["study"]."""
    if len(word) < 4 or not word.endswith("s") or word.endswith("ss"):
        return []
    if word.endswith("ies"):
        return [word[:-3] + "y"]
    return [word[:-1]] + ([word[:-2]] if word.endswith(("ches", "shes", "xes", "ses")) else [])


def base_title(title: str) -> str:
    """"Mercury (planet)" → "Mercury"; the part in brackets only tells same-named concepts apart."""
    return re.sub(r"\s*\([^)]*\)$", "", title).strip() or title


@dataclass
class ConceptIndex:
    ids: np.ndarray  # concept id per row
    titles: list[str]
    categories: list[str | None]
    pageviews: np.ndarray
    vectors: np.ndarray  # (n, 384) float32, unit length; rows without an embedding are zero
    by_qid: dict[str, int] = field(default_factory=dict)
    by_name: dict[tuple[str, ...], list[int]] = field(default_factory=lambda: defaultdict(list))
    word_counts: Counter = field(default_factory=Counter)  # how many names contain each word

    @classmethod
    def build(cls, rows: list[tuple[int, str, str | None, str | None, int]], aliases: list[tuple[int, str]],
              vectors: np.ndarray) -> ConceptIndex:
        """rows: (id, title, qid, category, pageviews), in the same order as `vectors`."""
        index = cls(ids=np.array([r[0] for r in rows], dtype=np.int64), titles=[r[1] for r in rows],
                    categories=[r[3] for r in rows], pageviews=np.array([r[4] or 0 for r in rows]), vectors=vectors)
        row_of = {cid: i for i, cid in enumerate(index.ids.tolist())}
        for i, (_, title, qid, _, _) in enumerate(rows):
            if qid:
                index.by_qid[qid] = i
            index._add(base_title(title), i)
        for cid, alias in aliases:
            if cid in row_of:
                index._add(alias, row_of[cid])
        index.word_counts = Counter(w for key in index.by_name for w in set(key))
        return index

    def _add(self, name: str, row: int) -> None:
        key = words(name)
        if key and len(key) <= MAX_PHRASE_WORDS and row not in self.by_name[key]:
            self.by_name[key].append(row)

    def phrases_in(self, text: str) -> dict[tuple[str, ...], list[int]]:
        """Every concept name that appears in `text` as whole words, also as a plural ("Ciliates")."""
        w = words(text)
        found = {}
        for n in range(1, min(MAX_PHRASE_WORDS, len(w)) + 1):
            for i in range(len(w) - n + 1):
                phrase = w[i:i + n]
                for key in (phrase, *(phrase[:-1] + (s,) for s in singulars(phrase[-1]))):
                    if (rows := self.by_name.get(key)) is not None:
                        found[phrase] = found.get(phrase, []) + [r for r in rows if r not in found.get(phrase, [])]
        return found

    def exact(self, name: str) -> list[int]:
        return self.by_name.get(words(name), [])


def parse_halfvec(text: str) -> np.ndarray:
    return np.fromstring(text[1:-1], sep=",", dtype=np.float32)


def load(conn) -> ConceptIndex:
    """Usable concepts, their aliases and embeddings. Embeddings are cached on disk per model run,
    since parsing 193K vectors from text takes a while."""
    rows = conn.execute(
        "SELECT id, title, qid, category, pageviews_30d FROM concepts WHERE excluded_reason IS NULL ORDER BY id"
    ).fetchall()
    stamp = conn.execute(
        "SELECT count(embedding), max(embedded_at) FROM concepts WHERE excluded_reason IS NULL").fetchone()
    cache = CACHE_DIR / f"concept-vectors-{len(rows)}-{stamp[0]}-{stamp[1]:%Y%m%d%H%M%S}.npy" if stamp[1] else None
    if cache and cache.exists():
        vectors = np.load(cache)
    else:
        vectors = np.zeros((len(rows), 384), dtype=np.float32)
        row_of = {r[0]: i for i, r in enumerate(rows)}
        for cid, vec in conn.execute(
                "SELECT id, embedding::text FROM concepts WHERE excluded_reason IS NULL AND embedding IS NOT NULL"):
            vectors[row_of[cid]] = parse_halfvec(vec)
        if cache:
            CACHE_DIR.mkdir(exist_ok=True)
            for old in CACHE_DIR.glob("concept-vectors-*.npy"):
                old.unlink()
            np.save(cache, vectors)
    aliases = conn.execute("SELECT concept_id, alias FROM concept_aliases").fetchall()
    return ConceptIndex.build(rows, aliases, vectors)
