"""Plain-text cleanup shared by sources whose fields carry markup."""

import html
import re

MAX_SUMMARY_CHARS = 1500


def plain(text: str | None) -> str | None:
    """Drop tags and entities, collapse whitespace; None when nothing is left."""
    if not text:
        return None
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip() or None


def shorten(text: str | None, limit: int = MAX_SUMMARY_CHARS) -> str | None:
    if text and len(text) > limit:
        return text[:limit].rsplit(" ", 1)[0] + "…"
    return text
