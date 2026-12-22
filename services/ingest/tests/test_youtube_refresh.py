import argparse
import asyncio
import copy

import pytest

from tangent_ingest import youtube_refresh
from tangent_ingest.connector import Fatal
from tangent_ingest.sources.youtube import YouTubeConnector
from tests.test_youtube import VIDEO


class Database:
    def __init__(self, ids):
        self.ids, self.deleted = ids, []

    def execute(self, sql, params):
        if sql.startswith("DELETE"):
            self.deleted += params[0]
            return []
        return [(i,) for i in self.ids]


class Sink:
    def __init__(self, lost=0):
        self.sent, self.lost = [], lost

    def send(self, node):
        self.sent.append(node.external_id)

    def flush(self):
        return self.lost


def video(id_, **status):
    v = copy.deepcopy(VIDEO)
    v["id"] = id_
    v["status"] |= status
    return v


def run(ids, answers, sink):
    connector = YouTubeConnector(argparse.Namespace(per_channel=0, max_units=10, only=None))
    asked = []

    async def details(batch):
        asked.append(batch)
        return [answers[i] for i in batch if i in answers]

    connector.details = details
    db = Database(ids)
    try:
        return asyncio.run(youtube_refresh.refresh(db, connector, sink)), db, asked
    except Fatal as e:
        return e, db, asked


def test_confirms_what_is_there_and_deletes_what_is_not():
    sink = Sink()
    result, db, _ = run(["a", "gone", "private"], {"a": video("a"), "private": video("private", embeddable=False)}, sink)
    assert result == (1, 2) and sink.sent == ["a"] and db.deleted == ["gone", "private"]


def test_asks_fifty_at_a_time():
    ids = [f"v{i}" for i in range(120)]
    result, db, asked = run(ids, {i: video(i) for i in ids}, Sink())
    assert result == (120, 0) and [len(b) for b in asked] == [50, 50, 20] and db.deleted == []


@pytest.mark.parametrize(("answers", "sink"), [({}, Sink()), ({f"v{i}": video(f"v{i}") for i in range(40)}, Sink(lost=1))])
def test_deletes_nothing_when_something_is_wrong(answers, sink):
    result, db, _ = run([f"v{i}" for i in range(50)], answers, sink)
    assert isinstance(result, Fatal) and db.deleted == []
