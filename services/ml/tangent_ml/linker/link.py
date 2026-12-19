"""Decide which concepts one content item is about.

1. **Candidates.** Concept names (titles and Wikidata aliases) found in the item's title, maker,
   subjects and tags; the Wikidata ids its source gave; and the concepts whose embeddings are
   nearest the item's.
2. **Rerank.** Each candidate is scored by how close its embedding is to the item's (title, one-line
   description and opening text). A name that several concepts share goes to the closest one, and
   a name has to be backed by meaning: a video titled "Blood and Meat" is not about Blood.
3. **Decide.** Above a threshold that depends on the evidence, link; a little below it, the item is
   ambiguous and may go to an LLM (llm.py) when that is switched on; otherwise, no link.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from .index import ConceptIndex, words

MAX_LINKS = 3
NEAREST = 10
AMBIGUOUS_BAND = 0.12  # this close below a threshold, ask the LLM (when enabled)
MAX_ASK = 5  # candidates per LLM question
ASK_FLOOR = 0.64  # below this the LLM's yes was more often wrong than right (task 2.6)

# Similarity an item needs with a concept, by the strongest evidence for it. Set by reading samples
# from every source. The 300-item eval (task 2.6) found these bars precise but strict; lowering the
# word and tag bars let in as many wrong topics as right ones, so near misses go to the LLM instead.
THRESHOLDS = {
    "curated": 0.50,  # the source's own Wikidata id for the object or its artist (the Met)
    "name": 0.60,  # the maker or a depicted person, matching a concept name exactly
    "person": 0.50,  # a person's full name in the title: strong evidence; a talk-show guest scores low
    "title": 0.66,  # any other concept name of two or more words in the title
    "rare-word": 0.62,  # a one-word name in the title that hardly any concept name uses (Warfarin)
    "title-word": 0.70,  # a one-word concept name in the title: often a common word (Justice, Blood)
    "tag": 0.70,  # a tag, subject or the source's topic hint
    "embedding": 0.80,  # nothing but meaning
}
RANK = list(THRESHOLDS)  # strongest evidence first
NAME_EVIDENCE = ("name", "person", "title", "rare-word", "title-word", "tag")
RARE = 2  # at most this many concept names contain the word
# Concept categories (from Wikipedia short descriptions) that are people.
PEOPLE = {
    "actor", "player", "singer", "politician", "musician", "businessperson", "writer", "comedian", "wrestler",
    "artist", "model", "monarch", "director", "journalist", "rapper", "filmmaker", "personality", "president",
    "author", "producer", "officer", "cricketer", "minister", "coach", "boxer", "guitarist", "activist", "leader",
    "painter", "poet", "philosopher", "scientist", "physicist", "mathematician", "composer", "novelist",
    "playwright", "screenwriter", "photographer", "athlete", "footballer", "presenter", "entrepreneur", "general",
    "emperor", "king", "queen", "drummer", "dancer", "chef", "economist", "historian", "architect", "inventor",
}


@dataclass
class Item:
    """The parts of a ContentNode the linker reads."""
    source: str
    external_id: str
    title: str
    description: str | None = None
    text: str | None = None  # summary, abstract or video description
    names: list[str] = field(default_factory=list)  # makers, artists, people depicted
    tags: list[str] = field(default_factory=list)
    hints: list[tuple[str, str]] = field(default_factory=list)  # (qid, "curated" | "tag")
    publisher: str | None = None  # a video's channel: its name in a title says who, not what about
    branding: set[tuple[str, ...]] = field(default_factory=set)  # names in most of the channel's titles

    def embedding_text(self) -> str:
        opening = re.sub(r"https?://\S+", "", self.text or "")[:600]
        return ". ".join(p for p in (self.title, self.description, ", ".join(self.names[:3]), opening) if p)


@dataclass
class Link:
    concept_id: int
    title: str
    confidence: float
    method: str  # the evidence that decided it, a key of THRESHOLDS, or "llm"
    similarity: float


@dataclass
class Decision:
    links: list[Link]
    ambiguous: list[Link]  # below the bar but close: what an LLM is asked about, when on


def item_from_node(node: dict) -> Item:
    """A ContentNode (as JSON) → Item, per source."""
    meta = node.get("meta") or {}
    names, tags, hints, publisher = [], [], [], None
    source = node["source"]
    if source == "met":
        names = [n for n in [meta.get("artist")] if n]
        tags = list(meta.get("tags") or [])
        hints = [(h["qid"], "curated" if h.get("role") in ("object", "artist") else "tag")
                 for h in meta.get("qid_hints") or []]
    elif source == "smithsonian":
        names = [n for n in [meta.get("maker"), *(meta.get("depicts") or [])] if n]
        tags = list(meta.get("topics") or [])
    elif source == "openalex":
        tags = [t for t in [meta.get("topic")] if t]
        hints = [(h["qid"], "tag") for h in meta.get("qid_hints") or [] if (h.get("level") or 0) >= 2]
    elif source == "youtube":
        # Uploaders paste the same keywords on every video (Netflix, a show's whole cast), so a
        # video's tags are not used: a sample of tag links on videos was half wrong.
        publisher = meta.get("channel")
    text = node.get("summary") or meta.get("video_description")
    return Item(source=source, external_id=node["external_id"], title=node["title"],
                description=node.get("description"), text=text, names=names, tags=tags, hints=hints,
                publisher=publisher)


def candidates(item: Item, index: ConceptIndex) -> dict[int, tuple[str, tuple[str, ...] | None]]:
    """Concept row → the strongest evidence for it, and the name it was found by (None for an id)."""
    found: dict[int, tuple[str, tuple[str, ...] | None]] = {}

    def add(rows, evidence, name=None):
        for r in rows:
            if r not in found or RANK.index(evidence) < RANK.index(found[r][0]):
                found[r] = (evidence, name)

    for qid, kind in item.hints:
        if (r := index.by_qid.get(qid)) is not None:
            add([r], kind)
    for name in item.names:
        add(index.exact(person_name(name)), "name", words(person_name(name)))
    for tag in item.tags:
        add(index.exact(tag), "tag", words(tag))
    phrases = index.phrases_in(item.title)
    publisher = words(item.publisher or "")
    for phrase, rows in phrases.items():
        # "Gladiator" inside "Gladiator II" is the longer name's, not a second concept.
        if any(len(other) > len(phrase) and contains(other, phrase) for other in phrases) \
                or (publisher and contains(publisher, phrase)) or phrase in item.branding:
            continue
        if len(phrase) == 1:
            add(rows, "rare-word" if index.word_counts[phrase[0]] <= RARE else "title-word", phrase)
        else:
            for row in rows:
                add([row], "person" if index.categories[row] in PEOPLE else "title", phrase)
    return found


def contains(longer: tuple[str, ...], shorter: tuple[str, ...]) -> bool:
    n = len(shorter)
    return any(longer[i:i + n] == shorter for i in range(len(longer) - n + 1))


def person_name(name: str) -> str:
    """Catalogues file people surname first: "Muybridge, Eadweard" → "Eadweard Muybridge"."""
    name = re.sub(r"\s*\([^)]*\)", "", name).strip()
    parts = [p.strip() for p in name.split(",")]
    return f"{parts[1]} {parts[0]}" if len(parts) == 2 and all(p and not any(c.isdigit() for c in p) for p in parts) \
        else name


@dataclass
class Scored:
    row: int
    evidence: str
    similarity: float
    bar: float  # the similarity this evidence needs


def scored(item: Item, vector: np.ndarray, index: ConceptIndex) -> list[Scored]:
    """Every candidate concept for the item, with its similarity and the bar it must clear."""
    found = candidates(item, index)
    sims = index.vectors @ vector
    nearest = min(NEAREST, len(sims) - 1)
    for r in np.argpartition(-sims, nearest)[:nearest]:
        found.setdefault(int(r), ("embedding", None))
    best_per_name: dict[tuple[str, ...], tuple[float, int]] = {}
    # A name several concepts share (Mercury) counts only for the closest of them.
    for r, (evidence, name) in found.items():
        if name is not None and ((prev := best_per_name.get(name)) is None or sims[r] > prev[0]):
            best_per_name[name] = (float(sims[r]), r)
    keep = {r for _, r in best_per_name.values()}
    return [Scored(r, evidence, float(sims[r]), THRESHOLDS[evidence]) for r, (evidence, name) in found.items()
            if (name is None or r in keep) and index.vectors[r].any()]


def decide(item: Item, vector: np.ndarray, index: ConceptIndex) -> Decision:
    links, ambiguous = [], []
    for c in scored(item, vector, index):
        r = c.row
        link = Link(int(index.ids[r]), index.titles[r], confidence(c.similarity, c.bar), c.evidence,
                    round(c.similarity, 3))
        if c.similarity >= c.bar:
            links.append(link)
        elif c.similarity >= max(c.bar - AMBIGUOUS_BAND, ASK_FLOOR):
            ambiguous.append(link)
    links.sort(key=lambda link: (-link.confidence, -link.similarity))
    return Decision(links[:MAX_LINKS], sorted(ambiguous, key=lambda link: -link.similarity)[:MAX_ASK])


def confidence(sim: float, bar: float) -> float:
    """0.5 at the bar, rising to 1 at 0.2 above it."""
    return round(min(1.0, max(0.0, 0.5 + (sim - bar) * 2.5)), 3)
