"""What every source connector shares: fetch → normalize to ContentNode → produce to Kafka.

A connector is one file in `tangent_ingest/sources/` with one `Connector` subclass. It says how to
fetch a page of records after a cursor and how to turn one record into a ContentNode; this module
does the rest:

- **Retries:** `Http.get_json` retries 429, 5xx and network errors with exponential backoff plus
  jitter, honouring Retry-After. 401/403 stop the run at once (bad key or User-Agent).
- **Rate limits:** one limiter per run spaces request starts at least 1/rps seconds apart, however
  many requests a connector runs at once.
- **Checkpoints:** the cursor is saved only after Kafka has acknowledged every message of a page,
  so a crash or Ctrl-C loses nothing and re-sends at most one page (consumers are idempotent).
- **Metrics:** requests, retries, records fetched / produced / skipped (by reason) and throughput,
  printed per page and kept, cumulative, in the checkpoint file.

Run one with `python -m tangent_ingest <source>`; see `__main__.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, ClassVar, Protocol

import httpx

from .models import ContentNode

STATE_DIR = Path(__file__).resolve().parents[1] / ".state"
DEFAULT_USER_AGENT = "TangentDev/0.1 (local development; https://github.com/) httpx"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class Skip(Exception):
    """Raised by `Connector.normalize` for a record that should not become a ContentNode."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Fatal(Exception):
    """A failure retrying can't fix (bad credentials, blocked User-Agent): stop the run."""


@dataclass
class Page:
    records: list[Any]
    # Where the next page starts. None means this was the last page.
    next_cursor: str | None


@dataclass
class Metrics:
    requests: int = 0
    retries: int = 0
    pages: int = 0
    fetched: int = 0
    produced: int = 0
    skipped: Counter = field(default_factory=Counter)
    # The last few skipped records, to see what is being dropped without re-running.
    skipped_examples: list[str] = field(default_factory=list)

    def skip(self, reason: str, example: str) -> None:
        self.skipped[reason] += 1
        self.skipped_examples = (self.skipped_examples + [f"{reason}: {example}"])[-20:]

    def to_dict(self) -> dict:
        # not dataclasses.asdict: it rebuilds the Counter from (key, value) pairs and garbles it
        return {**{f.name: getattr(self, f.name) for f in fields(self)}, "skipped": dict(self.skipped)}

    def copy(self) -> Metrics:
        return Metrics(**{**self.to_dict(), "skipped": Counter(self.skipped), "skipped_examples": []})

    def since(self, before: Metrics) -> Metrics:
        """What changed after `before` (a copy taken earlier): one page's worth."""
        skipped = self.skipped - before.skipped
        new = min(len(self.skipped_examples), sum(skipped.values()))  # the examples added since
        delta = Metrics(skipped=skipped, skipped_examples=self.skipped_examples[len(self.skipped_examples) - new:])
        for name in ("requests", "retries", "pages", "fetched", "produced"):
            setattr(delta, name, getattr(self, name) - getattr(before, name))
        return delta

    def add(self, other: Metrics) -> None:
        for name in ("requests", "retries", "pages", "fetched", "produced"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.skipped.update(other.skipped)
        self.skipped_examples = (self.skipped_examples + other.skipped_examples)[-20:]


@dataclass
class Checkpoint:
    cursor: str | None = None
    done: bool = False
    totals: Metrics = field(default_factory=Metrics)

    @classmethod
    def load(cls, path: Path) -> Checkpoint:
        if not path.exists():
            return cls()
        data = json.loads(path.read_text())
        if "last_id" in data:  # written by the pre-2.1 backfill script: same meaning, old names
            totals = Metrics(produced=data.get("sent", 0))
            if data.get("missing"):
                totals.skipped["missing"] = data["missing"]
            return cls(cursor=str(data["last_id"]) if data["last_id"] else None, totals=totals)
        t = data.get("totals", {})
        totals = Metrics(**{**t, "skipped": Counter(t.get("skipped", {}))})
        return cls(cursor=data.get("cursor"), done=data.get("done", False), totals=totals)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"cursor": self.cursor, "done": self.done, "totals": self.totals.to_dict()}, indent=2))
        tmp.replace(path)  # atomic, so a crash never leaves a half-written checkpoint


class RateLimiter:
    """Spaces request starts at least 1/rps seconds apart across all concurrent callers."""

    def __init__(self, rps: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self._interval = 1.0 / rps
        self._next = 0.0
        self._lock = asyncio.Lock()
        self._clock, self._sleep = clock, sleep

    def pause(self, seconds: float) -> None:
        """Hold every caller back, not just the one that was refused."""
        self._next = max(self._next, self._clock() + seconds)

    async def wait(self) -> None:
        # One caller at a time, re-checking after each sleep: a pause then also holds requests that
        # were already queued, instead of letting them through on the schedule they were given.
        async with self._lock:
            while (delay := self._next - self._clock()) > 0:
                await self._sleep(delay)
            self._next = self._clock() + self._interval


class _Retry(Exception):
    def __init__(self, after: float, why: str):
        super().__init__(why)
        self.after = after


class Http:
    """JSON GETs through one rate limiter, with retries and request counts."""

    # A Retry-After longer than this means a quota ran out (OpenAlex resets daily): stop with the
    # checkpoint saved rather than sleep for hours.
    MAX_WAIT_SECONDS = 300
    BLOCK_PAUSE_SECONDS = 30

    def __init__(self, client: httpx.AsyncClient, limiter: RateLimiter, metrics: Metrics, attempts: int = 6,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.client, self.limiter, self.metrics = client, limiter, metrics
        self.attempts, self._sleep = attempts, sleep
        self.blocks_are_temporary = False  # see Connector.blocks_are_temporary

    async def get_json(self, url: str, params: dict | None = None,
                       retry_after: Callable[[Any], float | None] | None = None) -> Any:
        """GET and parse JSON. `retry_after(data)` lets a source ask for a retry on a 200 whose
        body says "busy" (Wikimedia's maxlag): return seconds to wait, or None to accept it."""
        for attempt in range(self.attempts):
            await self.limiter.wait()
            self.metrics.requests += 1
            try:
                resp = await self.client.get(url, params=params)
                if resp.status_code == 403 and self.blocks_are_temporary and attempt < self.attempts - 1:
                    self.limiter.pause(self.BLOCK_PAUSE_SECONDS)
                    raise _Retry(0, "HTTP 403")
                if resp.status_code in (401, 403):
                    raise Fatal(f"{resp.status_code} from {resp.url.host}: check the API key or User-Agent")
                if resp.status_code in RETRY_STATUSES:
                    raise _Retry(_seconds(resp.headers.get("retry-after")), f"HTTP {resp.status_code}")
                resp.raise_for_status()  # other 4xx: retrying won't help
                data = resp.json()
                wait = retry_after(data) if retry_after else None
                if wait is not None:
                    raise _Retry(wait, "source busy")
                return data
            except (_Retry, httpx.TransportError) as e:
                if isinstance(e, _Retry) and e.after > self.MAX_WAIT_SECONDS:
                    raise Fatal(f"{url} asks to wait {e.after / 3600:.1f} h (quota used up?): "
                                "progress is saved, re-run later") from e
                if attempt == self.attempts - 1:
                    raise httpx.HTTPError(f"gave up after {self.attempts} attempts: {e!r}") from e
                self.metrics.retries += 1
                hint = e.after if isinstance(e, _Retry) else 0
                await self._sleep(max(hint, 2**attempt) + random.random())
        raise AssertionError("unreachable")


def _seconds(value: str | None) -> float:
    try:
        return float(value) if value else 0.0
    except ValueError:  # Retry-After may be an HTTP date; fall back to our own backoff
        return 0.0


class Connector(ABC):
    """One source. Subclasses set `source` and implement `fetch_page` and `normalize`."""

    source: ClassVar[str]  # names the Kafka topic: raw.content.<source>
    rps: ClassVar[float] = 5  # default politeness; --rps overrides
    page_size: ClassVar[int] = 1000  # records per checkpoint
    # True for a keyless source whose firewall answers 403 when it wants less traffic: pause all
    # requests and retry, and stop the run if it keeps refusing.
    blocks_are_temporary: ClassVar[bool] = False

    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.http: Http  # set by run() before the first fetch

    @classmethod
    def add_arguments(cls, parser: argparse.ArgumentParser) -> None:
        """Source-specific CLI options."""

    def headers(self) -> dict[str, str]:
        return {"User-Agent": os.getenv("INGEST_USER_AGENT") or DEFAULT_USER_AGENT}

    def checkpoint_name(self) -> str | None:
        """File name under .state/, or None for a one-off run that should not resume."""
        return self.source

    async def open(self) -> None:
        """Acquire resources (database connections) before the first page."""

    async def close(self) -> None:
        """Release them after the last page, also on errors."""

    @abstractmethod
    async def fetch_page(self, cursor: str | None, size: int) -> Page:
        """Up to `size` records after `cursor` (None: from the start), and where the next page starts."""

    @abstractmethod
    def normalize(self, record: Any) -> ContentNode:
        """One record as a ContentNode; raise Skip(reason) for records that shouldn't be one."""

    def describe(self, record: Any) -> str:
        """A short label for a record in skip examples."""
        return str(record)[:80]


class Sink(Protocol):
    def send(self, node: ContentNode) -> None: ...

    def flush(self) -> int:
        """Block until everything sent is acknowledged; return how many were not."""
        ...


class KafkaSink:
    def __init__(self):
        from .kafka import ContentProducer

        self._producer = ContentProducer()

    def send(self, node: ContentNode) -> None:
        self._producer.send(node)

    def flush(self) -> int:
        return self._producer.flush_all()


class PrintSink:
    """--dry-run: print the first few nodes instead of producing them."""

    def __init__(self, show: int = 3):
        self.shown, self.show = 0, show

    def send(self, node: ContentNode) -> None:
        if self.shown < self.show:
            print(node.model_dump_json(indent=2))
            self.shown += 1

    def flush(self) -> int:
        return 0


async def run(connector: Connector, sink: Sink, *, limit: int | None = None, restart: bool = False,
              save: bool = True, rps: float | None = None, state_dir: Path = STATE_DIR,
              log: Callable[[str], None] = print) -> Metrics:
    """Fetch, normalize and produce pages until the source is exhausted or `limit` records are done.

    Returns this run's metrics; cumulative totals go to the checkpoint.
    """
    name = connector.checkpoint_name()
    path = state_dir / f"{name}.json" if name and save else None
    state = Checkpoint() if restart or path is None else Checkpoint.load(path)
    if state.done:
        log(f"{connector.source}: already complete (use --restart to fetch again)")
        return Metrics()
    if state.cursor:
        log(f"{connector.source}: resuming after {state.cursor} ({state.totals.produced} produced so far)")

    metrics = Metrics()
    started = time.monotonic()
    limiter = RateLimiter(rps or connector.rps)
    async with httpx.AsyncClient(headers=connector.headers(), timeout=30, follow_redirects=True) as client:
        connector.http = Http(client, limiter, metrics)
        connector.http.blocks_are_temporary = connector.blocks_are_temporary
        await connector.open()
        try:
            while limit is None or metrics.fetched < limit:
                before = metrics.copy()
                size = connector.page_size if limit is None else min(connector.page_size, limit - metrics.fetched)
                page = await connector.fetch_page(state.cursor, size)
                for record in page.records:
                    try:
                        sink.send(connector.normalize(record))
                        metrics.produced += 1
                    except Skip as s:
                        metrics.skip(s.reason, connector.describe(record))
                metrics.fetched += len(page.records)
                metrics.pages += 1
                if sink.flush() > 0:
                    raise SystemExit("Kafka did not acknowledge every message; checkpoint not advanced, re-run to resume")

                state.totals.add(metrics.since(before))
                state.cursor = page.next_cursor or state.cursor
                state.done = page.next_cursor is None
                if path:
                    state.save(path)
                rate = metrics.produced / max(time.monotonic() - started, 1e-9)
                if page.records:  # the empty page that ends a run has nothing to report
                        log(f"{connector.source}: at {state.cursor}  produced {metrics.produced}  "
                        f"skipped {sum(metrics.skipped.values())}  {metrics.requests} requests "
                        f"({metrics.retries} retries)  {rate:.0f}/s")
                if state.done:
                    break
        finally:
            await connector.close()
    skipped = ", ".join(f"{k} {v}" for k, v in metrics.skipped.most_common()) or "none"
    log(f"{connector.source}: done, {metrics.produced} produced, skipped: {skipped}")
    return metrics
