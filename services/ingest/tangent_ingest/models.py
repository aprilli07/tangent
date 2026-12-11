"""The one message shape every connector produces. Adding a source = writing a new connector
that emits ContentNode; nothing downstream changes."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl

Kind = Literal["article", "video", "paper", "object"]


class ContentNode(BaseModel):
    source: str  # wikipedia | youtube | openalex | smithsonian | met
    external_id: str
    kind: Kind
    title: str
    summary: str | None = None
    # One-line description of what the thing is ("2008 studio album by Taylor Swift"). Wikipedia
    # has one for most articles; trail scoring reads the category from it.
    description: str | None = None
    url: HttpUrl
    media_url: HttpUrl | None = None
    license: str | None = None
    attribution: str | None = None
    # Wikidata IDs when the source already tells us (Wikipedia does); otherwise the entity
    # linker fills these in downstream.
    qids: list[str] = Field(default_factory=list)
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def topic(self) -> str:
        return f"raw.content.{self.source}"

    @property
    def key(self) -> str:
        return f"{self.source}:{self.external_id}"
