import gzip
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from tangent_ml.main import app
from tangent_ml.next_click.data import NEAREST, Lists, nearest, read_month
from tangent_ml.next_click.features import NAMES, Topic, rows
from tangent_ml.next_click.serve import QUERY, NextClick
from tangent_ml.next_click.train import ndcg, run


def topic(title, summary="", category=None, direct=0):
    return Topic(title, summary, category, direct)


def test_names_are_found_as_whole_words_without_their_brackets():
    turing = topic("Alan Turing", "He studied under Alonzo Church and wrote no Python.")
    assert turing.mentions(topic("Alonzo Church"))
    assert turing.mentions(topic("Python (programming language)"))
    assert not turing.mentions(topic("Alonzo Churchill"))
    assert not turing.mentions(topic("Pyth"))
    assert not turing.mentions(topic("(...)"))  # no name left to look for


def test_features_describe_the_pair_in_both_directions():
    a = topic("Alonzo Church", "He supervised Alan Turing.", "logician", 99)
    b = topic("Alan Turing", "A pioneer.", "logician", 999)
    c = topic("George Church (geneticist)", "An American geneticist.", "geneticist", 9)
    first, second = (dict(zip(NAMES, r, strict=True)) for r in rows(a, [(b, 0.8, 2, 0), (c, 0.7, 0, 1)]))
    assert first["in_source"] == 1 and first["in_candidate"] == 0
    assert first["same_category"] == 1 and second["same_category"] == 0
    assert first["similarity_gap"] == 0 and round(second["similarity_gap"], 6) == 0.1
    assert round(first["direct"], 6) == 3 and round(first["direct_ratio"], 6) == 1
    assert (first["fact_to"], first["fact_from"], second["fact_from"]) == (2, 0, 1)
    assert second["shared_words"] == 0.5 and first["shared_words"] == 0


def test_a_month_gives_places_among_a_topics_links_and_arrivals_without_a_link(tmp_path: Path):
    lines = [("other-empty", "B", "external", 500), ("other-search", "B", "external", 900), ("Main_Page", "B", "other", 70)]
    lines += [("A", f"L{i:02}", "link", 100 - i) for i in range(12)]
    lines += [("A", '"\\"Weird_Al\\"_Yankovic"', "link", 1000), ("B", "A", "link", 50), ("A", "Not_ours", "link", 5000)]
    dump = tmp_path / "month.tsv.gz"
    dump.write_bytes(gzip.compress("".join("\t".join(map(str, row)) + "\n" for row in lines).encode()))
    titles = {"A": 1, "B": 2, '"Weird Al" Yankovic': 3} | {f"L{i:02}": 10 + i for i in range(12)}

    direct, labels = read_month(dump, titles, np.array([1]), tmp_path)

    assert direct == {2: 500}
    assert labels[1, 3] == labels[1, 10] == labels[1, 11] == 3
    assert labels[1, 12] == labels[1, 18] == 2
    assert labels[1, 19] == labels[1, 21] == 1
    assert (2, 1) not in labels  # B isn't one of the sources


def test_nearest_leaves_the_topic_itself_out_and_puts_the_closest_first():
    v = np.random.default_rng(1).normal(size=(80, 8)).astype(np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    near, sims = nearest(v, np.array([5, 70]), batch=1)
    assert 5 not in near[0] and 70 not in near[1]
    assert (np.diff(sims, axis=1) <= 0).all()
    assert near[0, 0] == np.argsort(-(v @ v[5]))[1]


def test_ndcg_rewards_the_clicked_ones_on_top():
    labels = np.zeros((1, NEAREST), dtype=int)
    labels[0, 4], labels[0, 7] = 3, 1
    scores = np.zeros((1, NEAREST))
    assert ndcg(labels.astype(float), labels)[0] == 1
    assert 0 < ndcg(scores, labels)[0] < 1  # all tied: the order they came in
    scores[0, 12:] = 1
    assert ndcg(scores, labels)[0] == 0  # neither is in the first ten


def made_up(signal: bool) -> tuple[Lists, Lists]:
    """1,500 lists where clicks follow popularity and mentions together, or nothing at all."""
    rng = np.random.default_rng(7)
    n = 1500
    x = rng.random((n * NEAREST, len(NAMES))).astype(np.float32)
    x[:, NAMES.index("similarity")] = -np.sort(-x[:, 0].reshape(n, NEAREST), axis=1).ravel() * 0.3 + 0.55
    want = (x[:, NAMES.index("direct")] + (x[:, NAMES.index("in_source")] > 0.8)).reshape(n, NEAREST)

    def month():
        noisy = want + rng.normal(0, 0.1, want.shape) if signal else rng.random(want.shape)
        place = np.argsort(np.argsort(-noisy, axis=1), axis=1)
        return Lists(np.arange(n), np.zeros((n, NEAREST), dtype=int), x, np.select([place < 2, place < 5], [3, 1], 0))

    return month(), month()


def test_it_wins_when_there_is_something_to_learn_and_not_from_chance():
    _, learned = run(*made_up(signal=True), rounds=60)
    assert learned["wins"] and learned["ndcg10"] > 0.8
    _, nothing = run(*made_up(signal=False), rounds=60)
    assert not nothing["wins"]


def test_the_saved_ranker_puts_a_mentioned_topic_before_one_that_shares_a_name(monkeypatch):
    church = ("Alonzo Church", "An American logician who supervised Alan Turing.", "logician", 100)
    found = [(1, 2, *church, "George Church (geneticist)", "An American geneticist.", "geneticist", 100, 0.71, 0, 0),
             (1, 3, *church, "Alan Turing", "Studied under Alonzo Church.", "mathematician", 9000, 0.70, 0, 1)]

    async def order(self, lists):
        assert lists == {1: [2, 3]}
        return self.rank(found)

    monkeypatch.setattr(NextClick, "order", order)
    with TestClient(app) as client:
        body = {"lists": [{"source": 1, "candidates": [2, 3]}]}
        assert client.post("/next-clicks", json=body).json() == {"lists": [{"source": 1, "candidates": [3, 2]}]}
        assert client.post("/next-clicks", json={"lists": []}).status_code == 422


def test_the_features_come_from_the_tables(db):
    unit = "[1" + ",0" * 383 + "]"
    a, b, bare = (db.execute("INSERT INTO concepts (title, summary, in_direct_30d, embedding) VALUES (%s, %s, 7, %s) "
                             "RETURNING id", (t, f"About {t}.", v)).fetchone()[0]
                  for t, v in (("A", unit), ("B", unit), ("Bare", None)))
    db.execute("INSERT INTO concept_relations VALUES (%s, %s, 'P361'), (%s, %s, 'P527'), (%s, %s, 'P1')", (a, b, a, b, b, a))
    found = db.execute(QUERY, ([a, a], [b, bare])).fetchall()
    assert found == [(a, b, "A", "About A.", None, 7, "B", "About B.", None, 7, 1.0, 2, 1)]
    assert NextClick(None).rank(found) == {a: [b]}
    assert NextClick(None).rank([]) == {}
