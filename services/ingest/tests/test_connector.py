"""The framework, through a made-up source: what any connector gets for free."""

import argparse
import asyncio
import json

import httpx
import pytest

from tangent_ingest.__main__ import available, load
from tangent_ingest.connector import (
    Checkpoint,
    Connector,
    Fatal,
    Http,
    Metrics,
    Page,
    RateLimiter,
    Skip,
    run,
)
from tangent_ingest.models import ContentNode


class Numbers(Connector):
    """Records are 1..total; odd multiples of 5 are skipped; page `fail_at` raises once."""

    source = "numbers"
    page_size = 4

    def __init__(self, total=10, fail_at=None):
        super().__init__(argparse.Namespace())
        self.total, self.fail_at, self.opened, self.closed = total, fail_at, 0, 0

    async def open(self):
        self.opened += 1

    async def close(self):
        self.closed += 1

    async def fetch_page(self, cursor, size):
        start = int(cursor or 0)
        if self.fail_at is not None and start >= self.fail_at:
            self.fail_at = None
            raise RuntimeError("source went away")
        records = list(range(start + 1, min(start + size, self.total) + 1))
        return Page(records, str(records[-1]) if records and records[-1] < self.total else None)

    def normalize(self, n):
        if n % 5 == 0 and n % 2:
            raise Skip("odd multiple of 5")
        return ContentNode(source="numbers", external_id=str(n), kind="article", title=f"#{n}",
                           url=f"https://example.org/{n}")


class ListSink:
    def __init__(self, unacked=0):
        self.nodes, self.unacked = [], unacked

    def send(self, node):
        self.nodes.append(node)

    def flush(self):
        return self.unacked


def go(connector, sink, tmp_path, **kw):
    return asyncio.run(run(connector, sink, state_dir=tmp_path, log=lambda _: None, **kw))


def test_runs_every_page_and_counts_what_it_skipped(tmp_path):
    sink, c = ListSink(), Numbers()
    m = go(c, sink, tmp_path)
    assert [n.external_id for n in sink.nodes] == [str(i) for i in range(1, 11) if i != 5]
    assert (m.fetched, m.produced, m.pages, dict(m.skipped)) == (10, 9, 3, {"odd multiple of 5": 1})
    assert m.skipped_examples == ["odd multiple of 5: 5"]
    assert (c.opened, c.closed) == (1, 1)
    saved = Checkpoint.load(tmp_path / "numbers.json")
    assert saved.done and saved.totals.produced == 9 and saved.totals.pages == 3
    # a finished source isn't fetched again unless asked
    assert go(Numbers(), ListSink(), tmp_path).fetched == 0
    assert go(Numbers(), ListSink(), tmp_path, restart=True).fetched == 10


def test_limit_stops_early_and_the_next_run_resumes(tmp_path):
    first, second = ListSink(), ListSink()
    assert go(Numbers(), first, tmp_path, limit=6).fetched == 6  # one page of 4, one of 2
    go(Numbers(), second, tmp_path)
    assert [n.external_id for n in first.nodes + second.nodes] == [str(i) for i in range(1, 11) if i != 5]
    totals = Checkpoint.load(tmp_path / "numbers.json").totals
    assert (totals.fetched, totals.produced, totals.skipped["odd multiple of 5"]) == (10, 9, 1)


def test_a_crash_keeps_the_last_acknowledged_page(tmp_path):
    c = Numbers(fail_at=4)
    with pytest.raises(RuntimeError):
        go(c, ListSink(), tmp_path)
    assert c.closed == 1  # resources released on errors too
    assert Checkpoint.load(tmp_path / "numbers.json").cursor == "4"
    sink = ListSink()
    go(c, sink, tmp_path)
    assert sink.nodes[0].external_id == "6"  # 5 is skipped; nothing before it is fetched again


def test_unacknowledged_messages_do_not_advance_the_checkpoint(tmp_path):
    with pytest.raises(SystemExit):
        go(Numbers(), ListSink(unacked=1), tmp_path)
    assert not (tmp_path / "numbers.json").exists()


def test_dry_runs_and_one_off_runs_save_nothing(tmp_path):
    go(Numbers(), ListSink(), tmp_path, save=False)
    assert list(tmp_path.iterdir()) == []


def test_reads_checkpoints_written_by_the_old_backfill(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"last_id": 200019, "sent": 193396, "missing": 8, "failed_batches": 0}))
    old = Checkpoint.load(path)
    assert (old.cursor, old.totals.produced, old.totals.skipped["missing"]) == ("200019", 193396, 8)
    old.save(path)
    assert Checkpoint.load(path).cursor == "200019"


def http_with(handler, attempts=3):
    waits = []

    async def sleep(s):
        waits.append(s)

    async def no_wait():
        return None

    limiter = RateLimiter(1000)
    limiter.wait = no_wait
    metrics = Metrics()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Http(client, limiter, metrics, attempts=attempts, sleep=sleep), metrics, waits


def test_retries_busy_and_failing_servers_honouring_retry_after():
    answers = iter([httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(503),
                    httpx.Response(200, json={"ok": True})])
    http, metrics, waits = http_with(lambda _req: next(answers))
    assert asyncio.run(http.get_json("https://example.org/x")) == {"ok": True}
    assert (metrics.requests, metrics.retries) == (3, 2)
    assert 7 <= waits[0] < 8 and 2 <= waits[1] < 3  # Retry-After, then exponential backoff


def test_retries_network_errors_and_busy_bodies_then_gives_up():
    def boom(req):
        raise httpx.ConnectError("refused", request=req)

    http, metrics, _ = http_with(boom)
    with pytest.raises(httpx.HTTPError, match="gave up after 3"):
        asyncio.run(http.get_json("https://example.org/x"))
    assert metrics.requests == 3

    busy = iter([{"busy": True}, {"busy": False}])
    http, metrics, _ = http_with(lambda _req: httpx.Response(200, json=next(busy)))
    data = asyncio.run(http.get_json("https://example.org/x", retry_after=lambda d: 1.0 if d["busy"] else None))
    assert data == {"busy": False} and metrics.retries == 1


@pytest.mark.parametrize(("status", "error"), [(403, Fatal), (401, Fatal), (404, httpx.HTTPStatusError)])
def test_does_not_retry_what_retrying_cannot_fix(status, error):
    http, metrics, _ = http_with(lambda _req: httpx.Response(status))
    with pytest.raises(error):
        asyncio.run(http.get_json("https://example.org/x"))
    assert metrics.requests == 1


class FakeTime:
    def __init__(self):
        self.now = 100.0

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        await asyncio.sleep(0)  # let the others run, as a real sleep would
        self.now += seconds


def test_rate_limiter_spaces_concurrent_requests():
    time, sent = FakeTime(), []
    limiter = RateLimiter(4, clock=time.clock, sleep=time.sleep)

    async def request():
        await limiter.wait()
        sent.append(time.now)

    async def burst():
        await asyncio.gather(*(request() for _ in range(4)))

    asyncio.run(burst())
    assert sent == [100.0, 100.25, 100.5, 100.75]  # the first goes now, then one every 1/rps seconds


def test_a_pause_also_holds_requests_already_queued():
    time, sent = FakeTime(), []
    limiter = RateLimiter(4, clock=time.clock, sleep=time.sleep)

    async def request():
        await limiter.wait()
        sent.append(time.now)
        if len(sent) == 2:
            limiter.pause(30)  # the second request is refused while two more wait their turn

    async def burst():
        await asyncio.gather(*(request() for _ in range(4)))

    asyncio.run(burst())
    assert sent == [100.0, 100.25, 130.25, 130.5]


def test_a_source_is_found_by_its_file_name():
    assert "wikipedia" in available()
    assert load("wikipedia").source == "wikipedia"
    with pytest.raises(SystemExit, match="unknown source"):
        load("nope")


def test_a_quota_reset_hours_away_stops_the_run_instead_of_sleeping():
    http, metrics, waits = http_with(lambda _req: httpx.Response(429, headers={"retry-after": "10563"}))
    with pytest.raises(Fatal, match="2.9 h"):
        asyncio.run(http.get_json("https://example.org/x"))
    assert waits == [] and metrics.requests == 1


def test_a_firewall_block_pauses_everyone_then_stops_the_run_if_it_lasts():
    answers = iter([httpx.Response(403), httpx.Response(200, json={"ok": True})])
    http, metrics, _ = http_with(lambda _req: next(answers))
    http.blocks_are_temporary = True
    paused = []
    http.limiter.pause = paused.append
    assert asyncio.run(http.get_json("https://example.org/x")) == {"ok": True}
    assert paused == [30] and metrics.retries == 1

    http, metrics, _ = http_with(lambda _req: httpx.Response(403))
    http.blocks_are_temporary = True
    with pytest.raises(Fatal, match="403"):
        asyncio.run(http.get_json("https://example.org/x"))
    assert metrics.requests == 3
