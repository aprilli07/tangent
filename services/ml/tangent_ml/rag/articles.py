"""A Wikipedia article as passages: its paragraphs and list items, without tables, notes and references."""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import quote, unquote

import httpx

URL = "https://en.wikipedia.org/api/rest_v1/page/html/{}"
# Wikimedia's robot policy (https://w.wiki/4wJS): say who is asking and how to reach them, at most 3 requests at
# once and under 5 a second. Without a contact it answers 403.
HEADERS = {"User-Agent": "tangent-bot/1.0 (https://github.com/aprilli07/tangent)"}

MAX_WORDS = 110  # about 150 tokens: several fit in a prompt, and each is about one thing
MIN_WORDS = 12
MAX_PASSAGES = 150  # the longest articles; what matters for a link is rarely after that
BLOCKS = {"p", "li", "blockquote", "dd"}
SKIP = {"title", "table", "sup", "style", "script", "figure", "math", "audio", "video"}
VOID = {"br", "img", "link", "meta", "hr", "input", "source", "wbr", "track", "area", "col"}
SKIP_CLASS = re.compile(r"\b(reflist|navbox|hatnote|infobox|sidebar|metadata|gallery|noprint|mw-references-wrap)\b")
END = {"references", "notes", "citations", "sources", "bibliography", "external links", "further reading", "see also",
       "footnotes", "works cited", "notes and references", "references and notes", "explanatory notes"}


@dataclass(frozen=True)
class Passage:
    heading: str  # '' for the introduction
    text: str
    links: frozenset[str] = field(default=frozenset(), compare=False)  # titles of the articles it links to


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Passage] = []
        self.heading = ""
        self._ended = False
        self._skip: list[str] = []  # open tags inside a skipped element
        self._in_heading = False
        self._text: list[str] = []
        self._links: set[str] = set()

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if tag == "br" and not self._skip:
                self._text.append(" ")
            return
        a = dict(attrs)
        if self._skip or tag in SKIP or SKIP_CLASS.search(a.get("class") or ""):
            self._skip.append(tag)
            return
        if tag in ("h2", "h3", "h4"):
            self._flush()
            self._in_heading = True
        elif tag in BLOCKS:
            self._flush()
        elif tag == "a" and a.get("rel") == "mw:WikiLink":
            self._links.add(unquote((a.get("href") or "").removeprefix("./").split("#")[0]).replace("_", " "))

    def handle_endtag(self, tag):
        if self._skip:
            if tag in self._skip:  # an unclosed tag inside doesn't keep it open
                while self._skip.pop() != tag:
                    pass
            return
        if tag in ("h2", "h3", "h4") and self._in_heading:
            self._in_heading = False
            self.heading = _tidy("".join(self._text))
            self._text, self._links = [], set()
            if tag == "h2":
                self._ended = self.heading.lower() in END
        elif tag in BLOCKS:
            self._flush()

    def handle_data(self, data):
        if not self._skip:
            self._text.append(data)

    def _flush(self):
        text = _tidy("".join(self._text))
        if text and not self._ended and not self._in_heading:
            self.blocks.append(Passage(self.heading, text, frozenset(self._links)))
        self._text, self._links = [], set()


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r" ([,.;:)])", r"\1", text).replace("()", "")


def _split(block: Passage) -> list[Passage]:
    """A long paragraph in parts, cut between sentences. A part keeps only the links whose name is in it."""
    if len(block.text.split()) <= MAX_WORDS:
        return [block]
    parts, now = [], []
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", block.text):
        words = sentence.split()
        if now and len(now) + len(words) > MAX_WORDS:
            parts.append(now)
            now = []
        now = now + words
    parts.append(now)
    texts = [" ".join(p) for p in parts]
    return [Passage(block.heading, t, frozenset(x for x in block.links if name(x).lower() in t.lower())) for t in texts]


def name(title: str) -> str:
    """The title as it is written in a sentence: without 'Python (programming language)'s brackets."""
    return re.sub(r"\s*\([^)]*\)$", "", title).strip() or title


def passages(html: str) -> list[Passage]:
    reader = _Reader()
    reader.feed(html)
    reader.close()
    out: list[Passage] = []
    for part in (p for b in reader.blocks for p in _split(b)):
        # Short lines, such as a list's, join the one before them under the same heading.
        short = len(part.text.split()) < MIN_WORDS or (out and len(out[-1].text.split()) < MIN_WORDS)
        if out and short and out[-1].heading == part.heading \
                and len(out[-1].text.split()) + len(part.text.split()) <= MAX_WORDS:
            out[-1] = Passage(part.heading, f"{out[-1].text} {part.text}", out[-1].links | part.links)
        else:
            out.append(part)
    return [p for p in out if len(p.text.split()) >= 5][:MAX_PASSAGES]


async def fetch(client: httpx.AsyncClient, title: str) -> list[Passage]:
    """The article's passages; none if there is no such page. Follows redirects between titles."""
    response = await client.get(URL.format(quote(title.replace(" ", "_"), safe="")), headers=HEADERS, timeout=15,
                                follow_redirects=True)
    if response.status_code == 404:
        return []
    response.raise_for_status()
    return passages(response.text)
