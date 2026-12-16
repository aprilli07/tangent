import argparse
import asyncio
import copy

import httpx
import pytest

from tangent_ingest.connector import Fatal, Http, Metrics, RateLimiter, Skip
from tangent_ingest.sources import youtube
from tangent_ingest.sources.youtube import (
    DailyUnits,
    YouTubeConnector,
    duration_seconds,
    length,
    region_blocked,
)

VIDEO = {
    "id": "abc123",
    "snippet": {
        "title": "Why  x < y", "channelTitle": "Numberphile", "channelId": "UC1", "description": "Links: https://x",
        "publishedAt": "2019-05-01T10:00:00Z", "liveBroadcastContent": "none", "defaultAudioLanguage": "en-GB",
        "thumbnails": {"high": {"url": "https://i.ytimg.com/hq.jpg"}, "medium": {"url": "https://i.ytimg.com/mq.jpg"}},
    },
    "contentDetails": {"duration": "PT12M10S"},
    "status": {"privacyStatus": "public", "embeddable": True, "license": "youtube"},
}


@pytest.fixture
def connector(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "CHANNELS", {"UC1": "One", "UC2": "Closed", "UC3": "Empty", "UC4": "Four"})
    c = YouTubeConnector(argparse.Namespace(per_channel=3, max_units=100, only=None))
    c.units = DailyUnits(100, tmp_path / "units.json", today=lambda: "2026-12-15")
    return c


def with_mock(c, handler):
    async def no_wait(_):
        return None

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    c.http = Http(client, RateLimiter(1e9), Metrics(), sleep=no_wait)
    return c


def api(request):
    q = request.url.params
    path = request.url.path.rsplit("/", 1)[-1]
    if path == "channels":
        return httpx.Response(200, json={"items": [
            {"id": i, "contentDetails": {"relatedPlaylists": {"uploads": f"UU{i[2:]}"}}} for i in ("UC1", "UC3", "UC4")]})
    if path == "playlistItems":
        if q["playlistId"] == "UU3":
            return httpx.Response(404)
        start = int(q.get("pageToken", 0))
        n = int(q["maxResults"])
        return httpx.Response(200, json={
            "items": [{"contentDetails": {"videoId": f"{q['playlistId']}-{i}"}} for i in range(start, start + n)],
            "nextPageToken": str(start + n)})
    return httpx.Response(200, json={"items": [{"id": i} for i in q["id"].split(",")]})


def test_walks_channels_up_to_the_cap_and_passes_closed_ones(connector):
    async def go():
        c, seen, cursor = with_mock(connector, api), [], None
        await c.open()
        while True:
            page = await c.fetch_page(cursor, 2)
            seen += [v["id"] for v in page.records]
            if not (cursor := page.next_cursor):
                return seen

    assert asyncio.run(go()) == ["UU1-0", "UU1-1", "UU1-2", "UU4-0", "UU4-1", "UU4-2"]
    # 1 channels + 2 × (2 listings + 2 details) + the empty channel's listing
    assert connector.units.used() == 10


def test_only_some_channels(monkeypatch):
    monkeypatch.setattr(youtube, "CHANNELS", {"UC1": "One", "UC2": "Two"})
    monkeypatch.setattr(youtube, "DEEP", {"Two"})
    c = YouTubeConnector(argparse.Namespace(per_channel=3, max_units=100, only=["Two"]))
    assert list(c.channels) == ["UC2"] and c.depth("UC2") == 12
    assert c.checkpoint_name() is None  # leaves a full run's progress alone
    with pytest.raises(Fatal, match="Nope"):
        YouTubeConnector(argparse.Namespace(per_channel=3, max_units=100, only=["Nope"]))


def test_stops_at_the_daily_cap_and_counts_retries(connector):
    connector.units.cap = 3
    calls = []

    def flaky(request):
        calls.append(request)
        return httpx.Response(503) if len(calls) < 3 else api(request)

    async def go():
        with_mock(connector, flaky)
        await connector.open()
        await connector.fetch_page(None, 2)

    with pytest.raises(Fatal, match="midnight Pacific"):
        asyncio.run(go())
    assert len(calls) == 3 and connector.units.used() == 3


def test_units_reset_on_a_new_day(tmp_path):
    day = ["2026-12-15"]
    units = DailyUnits(5, tmp_path / "u.json", today=lambda: day[0])
    units.add(5)
    with pytest.raises(Fatal):
        units.check()
    day[0] = "2026-12-16"
    units.check()
    assert units.used() == 0


def test_key_is_required_and_sent_as_a_header(connector, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    with pytest.raises(Fatal):
        connector.headers()
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    assert connector.headers()["X-Goog-Api-Key"] == "k"


def test_normalize(connector):
    node = connector.normalize(VIDEO)
    assert node.topic == "raw.content.youtube" and node.kind == "video"
    assert node.title == "Why x < y"
    assert node.description == "Video (2019) by Numberphile, 12 min"
    assert str(node.media_url).endswith("mq.jpg")  # no black bars
    assert node.summary is None and node.meta["video_description"] == "Links: https://x"


@pytest.mark.parametrize("part, change, reason", [
    ("status", {"embeddable": False}, "can't be embedded"),
    ("status", {"privacyStatus": "unlisted"}, "can't be embedded"),
    ("snippet", {"liveBroadcastContent": "upcoming"}, "live or upcoming"),
    ("snippet", {"defaultAudioLanguage": "es"}, "not in English"),
    ("snippet", {"title": "Wow #shorts"}, "too short"),
    ("contentDetails", {"duration": "PT59S"}, "too short"),
    ("contentDetails", {"contentRating": {"ytRating": "ytAgeRestricted"}}, "age-restricted"),
    ("contentDetails", {"regionRestriction": {"blocked": ["CA"]}}, "blocked in the US or Canada"),
])
def test_skips(connector, part, change, reason):
    video = copy.deepcopy(VIDEO)
    video[part].update(change)
    with pytest.raises(Skip) as e:
        connector.normalize(video)
    assert e.value.reason == reason


def test_helpers():
    assert duration_seconds("PT1H2M3S") == 3723 and duration_seconds("P1DT1S") == 86401 and duration_seconds(None) == 0
    assert length(3723) == "1 h 2 min" and length(95) == "2 min"
    assert region_blocked({"allowed": ["US"]}) and not region_blocked({"allowed": ["US", "CA"]})
    assert not region_blocked({}) and not region_blocked({"blocked": ["DE"]})
