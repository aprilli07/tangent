import json
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from tangent_ml.experiment.data import Reader, load
from tangent_ml.experiment.run import report, start, stop
from tangent_ml.experiment.simulate import outcomes, population
from tangent_ml.experiment.stats import interleaved, split, uneven


def readers(arm, finished, count):
    return [Reader(arm=arm, finished=Counter({"all": int(i < finished)})) for i in range(count)]


def test_split_compares_trails_per_reader():
    r = split(readers("a", 105, 350) + readers("b", 140, 350))
    assert (r.a, r.b) == (0.3, 0.4) and r.wins
    assert r.low == pytest.approx(0.029, abs=0.002) and r.high == pytest.approx(0.171, abs=0.002)
    assert not split(readers("a", 3, 10) + readers("b", 4, 10)).wins
    assert split(readers("a", 140, 350) + readers("b", 105, 350)).loses
    assert not split(readers("b", 10, 10)).enough


def test_split_sees_more_reading_where_everyone_finishes_something():
    def group(arm, usual):
        return [Reader(arm=arm, finished=Counter({"all": usual + i % 3})) for i in range(75)]

    r = split(group("a", 2) + group("b", 3))
    assert r.wins and r.b - r.a == 1
    endless = [Reader(arm="b", finished=Counter({"all": 5000}))]
    assert split(group("a", 2) + group("b", 2) + endless).b < 4


def test_interleaving_counts_each_reader_once():
    keen = [Reader(opened=Counter(a=0, b=50))]
    others = [Reader(opened=Counter(a=2, b=1)) for _ in range(30)]
    r = interleaved(keen + others + [Reader() for _ in range(9)])
    assert r.loses and r.counted == 31
    assert not interleaved([Reader(opened=Counter(b=1))] * 19).enough


def test_a_broken_division_is_noticed():
    assert uneven(readers("a", 0, 70) + readers("b", 0, 30))
    assert not uneven(readers("a", 0, 55) + readers("b", 0, 45))


@pytest.mark.parametrize("kind", ["split", "interleave"])
def test_equal_orders_rarely_win_and_a_better_one_does(kind):
    same = outcomes(kind, population(kind, 0, 400, 1), 200, 400, 1)
    assert same["a"] + same["b"] < 40  # 5% of 400, and room for chance
    better = outcomes(kind, population(kind, 1.0, 400, 1), 710, 50, 1)
    assert better["b"] > 40


class People:
    """Writes what the API and the app would have, around `now`."""

    def __init__(self, conn, experiment, now):
        self.conn, self.experiment, self.now = conn, experiment, now

    def join(self):
        user = uuid.uuid4()
        self.conn.execute("INSERT INTO users (id) VALUES (%s)", (user,))
        return user

    def event(self, user, type_, day, trail=None, feed=None):
        self.conn.execute(
            "INSERT INTO interaction_events (event_id, user_id, trail_id, type, occurred_at, props) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (uuid.uuid4(), user, trail, type_, self.now + timedelta(days=day), json.dumps({"feedId": str(feed)} if feed else {})))

    def offer(self, user, arm=None, ranker=None, picks=(None, None)):
        feed, trails = uuid.uuid4(), [uuid.uuid4() for _ in picks]
        items = [{"trailId": str(t), "features": {}} | ({"pick": p} if p else {}) for t, p in zip(trails, picks, strict=True)]
        self.conn.execute("INSERT INTO feed_lists (id, user_id, ranker_id, experiment_id, arm, items) "
                          "VALUES (%s, %s, %s, %s, %s, %s)", (feed, user, ranker, self.experiment, arm, json.dumps(items)))
        return feed, trails


def ranker(conn, wins=True):
    return conn.execute("INSERT INTO ranker_models (model, features, metrics) VALUES ('x', '{}', %s) RETURNING id",
                        (json.dumps({"wins": wins}),)).fetchone()[0]


def running(conn):
    return conn.execute("SELECT id FROM experiments WHERE stopped_at IS NULL").fetchone()[0]


def test_what_counts_for_a_reader(db):
    start(db, "t", "interleave", 5, 7, same=True)
    p = People(db, running(db), datetime.now(UTC) - timedelta(days=30))

    u = p.join()
    feed, (a, b) = p.offer(u, picks=("a", "b"))
    p.event(u, "trail_complete", -1, a)  # before: says nothing about this list
    p.event(u, "feed_view", 0, feed=feed)
    p.event(u, "feed_open", 0.1, a, feed)
    p.event(u, "feed_open", 0.2, b, feed)
    p.event(u, "feed_open", 0.3, b, feed)  # twice is once
    p.event(u, "trail_complete", 0.4, b)
    later, (c, _) = p.offer(u, picks=("a", "b"))
    p.event(u, "feed_view", 8, feed=later)  # after their 7 days
    p.event(u, "feed_open", 8, c, later)

    quick = p.join()  # tapped before the app reported what was seen
    feed, (_, b) = p.offer(quick, picks=("a", "b"))
    p.event(quick, "feed_open", 1, b, feed)

    unseen = p.join()
    p.offer(unseen, picks=("a", "b"))
    p.event(unseen, "feed_view", 2, feed=feed)  # someone else's list

    first, second = load(db, running(db), 7, ranker=False)
    assert (first.lists, dict(first.opened), dict(first.finished)) == (1, {"all": 2, "a": 1, "b": 1}, {"all": 1, "a": 0, "b": 1})
    assert (second.lists, dict(second.opened), dict(second.finished)) == (1, {"all": 1, "b": 1}, {"all": 0, "b": 0})


def test_a_result_only_after_everyone_had_their_days_and_then_it_stays(db, capsys):
    with pytest.raises(SystemExit, match="No ranker has passed"):
        start(db, "t", "split", 60, 7, same=False)
    good = ranker(db)
    ranker(db, wins=False)
    start(db, "t", "split", 60, 7, same=False)
    with pytest.raises(SystemExit, match="still running"):
        start(db, "u", "split", 60, 7, same=False)
    assert db.execute("SELECT ranker_id FROM experiments").fetchone()[0] == good

    now = datetime.now(UTC)
    p = People(db, running(db), now - timedelta(days=20))
    for i in range(70):
        u, arm = p.join(), "ab"[i % 2]
        feed, (t, _) = p.offer(u, arm, good if arm == "b" and i != 1 else None)
        p.event(u, "feed_view", i / 10, feed=feed)
        if i >= 60 or (arm == "b") == (i % 10 != 0):  # the ten who came too late would change it
            p.event(u, "feed_open", i / 10, t, feed)
            p.event(u, "trail_complete", i / 10, t)

    assert report(db, now=p.now + timedelta(days=13.8)) is None  # the 60th joined on day 5.9
    text = capsys.readouterr().out
    assert "60 of 60 joined, 59 had" in text and "per reader" not in text
    r = report(db, now=p.now + timedelta(days=14))
    assert r.wins and r.counted == 60 and report(db) == r
    assert "1 of 30 lists went without the ranker" in capsys.readouterr().out

    stop(db, use=True)
    assert "is on for every" in capsys.readouterr().out
    assert db.execute("SELECT id FROM ranker_models WHERE active").fetchall() == [(good,)]
    with pytest.raises(SystemExit, match="new name"):
        start(db, "t", "split", 60, 7, same=False)


def test_stopping_early_switches_nothing_on(db, capsys):
    ranker(db)
    start(db, "t", "interleave", 20, 7, same=False)
    p = People(db, running(db), datetime.now(UTC) - timedelta(days=5))
    for _ in range(30):
        u = p.join()
        feed, (_, b) = p.offer(u, None, 1, picks=("a", "b"))
        p.event(u, "feed_open", 0, b, feed)
    stop(db, use=True)
    out = capsys.readouterr().out
    assert "Stopped too early" in out and "Nothing switched on" in out
    assert not db.execute("SELECT 1 FROM ranker_models WHERE active").fetchone()
    with pytest.raises(SystemExit, match="No experiment is running"):
        stop(db, use=False)
