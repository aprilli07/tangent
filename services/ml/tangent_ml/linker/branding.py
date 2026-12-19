"""Concept names a channel puts in most of its titles ("| CONAN on TBS", "Weekend Update", "Hot
Ones"): they name the show, not what a video is about, so the linker ignores them for that channel."""

from __future__ import annotations

from collections import Counter, defaultdict

from .index import ConceptIndex

MIN_VIDEOS = 20  # a channel needs this many videos before its habits count
SHARE = 0.20  # branding was in 25–98% of a channel's titles, real topics in at most 11%


def learn(titles_by_channel: dict[str, list[str]], index: ConceptIndex) -> dict[str, set[tuple[str, ...]]]:
    """Channel → names found in at least SHARE of its titles."""
    out: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for channel, titles in titles_by_channel.items():
        if len(titles) < MIN_VIDEOS:
            continue
        counts = Counter(name for t in titles for name in set(index.phrases_in(t)))
        out[channel] = {name for name, n in counts.items() if n >= SHARE * len(titles)}
    return out


def load(conn, index: ConceptIndex) -> dict[str, set[tuple[str, ...]]]:
    titles: dict[str, list[str]] = defaultdict(list)
    for channel, title in conn.execute(
            "SELECT raw->'meta'->>'channel', title FROM content_items WHERE source = 'youtube'"):
        titles[channel].append(title)
    return learn(titles, index)
