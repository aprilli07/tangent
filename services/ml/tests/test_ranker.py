import os

import numpy as np
import psycopg
import pytest
from fastapi.testclient import TestClient

from tangent_ml.main import app
from tangent_ml.ranker.data import Shown, usable
from tangent_ml.ranker.model import MIN_LISTS, Result, evaluate, matrix, names_in, ndcg, train
from tangent_ml.ranker.simulate import readers_lists


def test_ndcg_rewards_wanted_trails_on_top():
    assert ndcg([3, 1, 0]) == 1
    assert ndcg([0, 1, 3]) < ndcg([1, 3, 0]) < 1
    assert ndcg([0, 0, 1]) == pytest.approx(0.5)


def test_only_lists_with_a_preference_are_used():
    ignored, all_opened, mixed = (Shown("r", [{}, {}], labels) for labels in ([0, 0], [1, 1], [0, 2]))
    assert usable([ignored, all_opened, mixed]) == [mixed]


def test_a_missing_feature_is_missing_not_zero():
    x = matrix([{"a": 1.0}, {"b": 2.0}], ["a", "b"])
    assert np.isnan(x[0, 1]) and np.isnan(x[1, 0]) and x[1, 1] == 2


def test_learns_a_taste_and_passes_the_bar():
    result = evaluate(readers_lists(500, 50, taste=2.0, seed=1))
    assert result.wins and result.ranker > result.by_hand + 0.03


def test_random_clicks_do_not_pass():
    assert not any(evaluate(readers_lists(300, 30, taste=0.0, seed=seed)).wins for seed in range(3))


def test_a_win_on_too_little_data_does_not_count():
    assert not Result(MIN_LISTS - 1, 100, 0.5, 0.9, 0.3, 0.5).wins
    assert not Result(5000, 3, 0.5, 0.9, 0.3, 0.5).wins
    assert not Result(5000, 100, 0.5, 0.51, -0.01, 0.03).wins
    assert Result(5000, 100, 0.5, 0.6, 0.05, 0.15).wins


def test_rank_endpoint(monkeypatch):
    """The request RankerClientTest in services/api sends: names may be missing or unknown."""
    lists = readers_lists(200, 20, taste=1.0, seed=2)
    names = names_in(lists)
    model = train(lists, names)

    async def fetch(self, model_id):
        return (model.model_to_string(), names) if model_id == 7 else None

    monkeypatch.setattr("tangent_ml.ranker.serve.RankerStore._fetch", fetch)
    with TestClient(app) as client:
        rows = [{"novelty": 0.9, "interest": 1.0, "new_feature": 3.0}, {}]
        scores = client.post("/rank", json={"model": 7, "rows": rows}).json()["scores"]
        assert scores == pytest.approx(model.predict(matrix(rows, names)).tolist()) and len(scores) == 2
        assert client.post("/rank", json={"model": 8, "rows": rows}).status_code == 404


@pytest.mark.skipif("RANKER_TEST_DATABASE" not in os.environ, reason="needs an empty scratch database")
def test_from_events_to_a_ranker_in_use(capsys):
    """Only against a scratch database made for it: creates the tables it reads and fills them."""
    import json
    import uuid
    from datetime import UTC, datetime, timedelta

    from tangent_ml.ranker.data import load
    from tangent_ml.ranker.train import run

    with psycopg.connect(os.environ["RANKER_TEST_DATABASE"], autocommit=True) as conn:
        conn.execute("""
            CREATE TABLE interaction_events (event_id uuid, user_id uuid, trail_id uuid, type text,
                                             occurred_at timestamptz, props jsonb);
            CREATE TABLE feed_lists (id uuid, user_id uuid, ranker_id bigint, items jsonb,
                                     made_at timestamptz DEFAULT clock_timestamp());
            CREATE TABLE ranker_models (id bigserial, model text, features text[], metrics jsonb, active boolean,
                                        made_at timestamptz DEFAULT now())""")
        assert run(conn, use=True) is False  # nothing there yet

        now = datetime.now(UTC)
        people: dict[str, uuid.UUID] = {}

        def event(reader, type_, at, trail=None, **props):
            conn.execute("INSERT INTO interaction_events VALUES (%s, %s, %s, %s, %s, %s)",
                         (uuid.uuid4(), reader, trail, type_, now + timedelta(minutes=at), json.dumps(props)))

        lists = readers_lists(400, 40, taste=2.0, seed=3)
        for s in lists:
            reader = people.setdefault(s.reader, uuid.uuid4())
            feed, trails = uuid.uuid4(), [uuid.uuid4() for _ in s.labels]
            unseen = {"trailId": str(uuid.uuid4()), "features": {"novelty": 1.0}}
            items = [{"trailId": str(t), "features": f} for t, f in zip(trails, s.features, strict=True)] + [unseen]
            conn.execute("INSERT INTO feed_lists (id, user_id, items) VALUES (%s, %s, %s)", (feed, reader, json.dumps(items)))
            event(reader, "feed_view", 0, feedId=str(feed), seen=2)
            event(reader, "feed_view", 1, feedId=str(feed), seen=len(trails))
            for t, label in zip(trails, s.labels, strict=True):
                event(reader, "trail_complete", -60, t)  # before this list: says nothing about it
                if label:
                    event(reader, "feed_open", 2, t, feedId=str(feed), position=0)
                if label >= 2:
                    event(reader, "trail_complete", 5, t)
                if label == 3:
                    event(reader, "save", 4, t)
        event(uuid.uuid4(), "feed_view", 0, feedId="not an id", seen="many")

        loaded = load(conn)
        assert [(s.features, s.labels) for s in loaded] == [(s.features, s.labels) for s in lists]
        assert run(conn) is False
        assert "make ranker USE=1" in capsys.readouterr().out
        assert run(conn, use=True) and run(conn, use=True)
        assert conn.execute("SELECT count(*), count(*) FILTER (WHERE active), max(id) FILTER (WHERE active) = max(id) "
                            "FROM ranker_models").fetchone() == (3, 1, True)
