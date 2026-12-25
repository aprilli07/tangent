import asyncio
from dataclasses import replace

import httpx
import numpy as np
from psycopg_pool import AsyncConnectionPool
from test_bridges import CONCEPTS, MemoryStore, llm, reply

from tangent_ml import bridges as b
from tangent_ml.eval_passages import sign_test
from tangent_ml.judge import Verdict, judge_messages
from tangent_ml.rag.articles import MAX_WORDS, Passage, passages
from tangent_ml.rag.retrieve import best, by_name, fuse, words
from tangent_ml.rag.store import PassageSearch, is_repeat

INTRO = "Sfumato is a painting technique for softening the transition between colours in a picture, like smoke."
MODES = "It is one of four modes of painting of the Renaissance, along with cangiante, chiaroscuro and unione."
LIST = "Leonardo da Vinci Correggio and Raphael"  # short lines join the paragraph before them
PAGE = f"""<html><head><title>Sfumato</title></head><body><section>
<table class="infobox"><tr><td><p>Type: technique, which should be left out of the text altogether, always.</p></td></tr></table>
<p>{INTRO}<sup class="reference"><a href="./Sfumato#cite">[1]</a></sup></p></section>
<section><h2>Technique</h2><p>{MODES.replace("chiaroscuro", '<a rel="mw:WikiLink" href="./Chiaroscuro#Art">chiaroscuro</a>')}</p>
<ul><li>Leonardo da Vinci<br/></li><li>Correggio and Raphael</li></ul></section>
<section><h2>References</h2><ol><li>Hall, a long reference about something with more than twelve words in it, page 5, 1994.</li></ol></section>
<section><h2>Legacy</h2><p>{"A sentence of exactly seven words here. " * 30}</p></section></body></html>"""


def test_an_article_becomes_short_passages_without_tables_and_references():
    found = passages(PAGE)
    assert found[0] == Passage("", INTRO)
    assert found[1] == Passage("Technique", f"{MODES} {LIST}") and found[1].links == {"Chiaroscuro"}
    assert {p.heading for p in found[2:]} == {"Legacy"}
    assert len(found) == 4 and all(len(p.text.split()) <= MAX_WORDS for p in found)


def test_names_and_meaning_both_count():
    found = [Passage("", "Nothing to see."), Passage("", "Snakes of the jungle."), Passage("", "Written in Python by many."),
             Passage("Python", "A heading only.")]
    scores = by_name("Python (programming language)", found)
    assert scores.argmax() == 2 and scores[3] > 0 and scores[0] == scores[1] == 0
    assert words("The paintings of a glass class") == ["painting", "glass", "class"]
    assert fuse(np.array([0.9, 0.8, 0.1]), np.array([0, 5, 0])).argmax() == 1
    vectors = np.array([[0, 1], [1, 0], [0, 1], [0, 1]], dtype=np.float32)
    assert best("Python", np.array([1, 0], dtype=np.float32), found, vectors, 2) == [1, 2]
    assert best("Python", np.array([1, 0]), [], np.empty((0, 2)), 2) == []


def test_the_introduction_is_not_given_twice():
    assert is_repeat(INTRO, INTRO + " And more.")
    assert not is_repeat(MODES, INTRO)


def test_the_writer_and_the_judge_see_the_same_passages():
    a, c = replace(CONCEPTS[1], passages=("Inns: Caravanserais stood a day's journey apart.",)), CONCEPTS[2]
    for messages in (b.build_messages(a, c), judge_messages(a, c, "text")):
        assert "trade routes.\n\nInns: Caravanserais stood" in messages[1]["content"]


def write(replies, judged=(), passages=("Caravanserais lined it.",)):
    """Writes 1 -> 2 with these replies and verdicts; what was stored, what was asked, and how often it looked."""
    looked, asked = [], []

    async def lookup(src_id, src, dst_id, dst):
        looked.append((src_id, dst_id))
        return replace(src, passages=passages), dst

    def answer(request):
        asked.append(request.content.decode())
        return httpx.Response(200, json=reply(replies[len(asked) - 1]))

    verdicts = iter(judged)

    async def checker(src, dst, text):
        return Verdict(next(verdicts), True, [], None)

    store = MemoryStore(CONCEPTS)
    asyncio.run(b.BridgeService(store, llm(answer), checker if judged else None, lookup=lookup).get(1, 2))
    return store.rows[1, 2], asked, looked


def test_articles_are_only_looked_up_when_the_summaries_fail():
    row, asked, looked = write(["Inns lined the road."], [True])
    assert (row["text"], row["version"], len(asked), looked) == ("Inns lined the road.", "v2", 1, [])

    for first, verdicts in (("Wrong.", [False, True]), ("NO_CONNECTION", [True]), ("Concept B is an inn.", [True])):
        row, asked, looked = write([first, "Inns lined the road."], verdicts)
        assert (row["text"], row["version"], looked) == ("Inns lined the road.", "v3", [(1, 2)])
        assert "lined it" not in asked[0] and "lined it" in asked[1]


def test_no_bridge_is_stored_if_the_articles_do_not_help_either():
    row, asked, _ = write(["Wrong.", "Wrong too."], [False, False])
    assert row["text"] is None and [r["text"] for r in row["check"].notes["rejected"]] == ["Wrong.", "Wrong too."]
    row, asked, looked = write(["NO_CONNECTION"], passages=())
    assert (row["text"], row["version"], len(asked), len(looked)) == (None, "v2", 1, 1)  # nothing new to ask about


def search(db, answer, encode=None, times=1):
    """What each call finds for Sfumato and Chiaroscuro, with Wikipedia played by `answer`."""
    ids = [db.execute("INSERT INTO concepts (title, summary) VALUES (%s, 'x') ON CONFLICT (title) DO UPDATE "
                      "SET summary = 'x' RETURNING id", (t,)).fetchone()[0] for t in ("Sfumato", "Chiaroscuro")]
    a, c = b.ConceptText("Sfumato", INTRO, ""), b.ConceptText("Chiaroscuro", "Strong contrasts of light.", "")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http, \
                AsyncConnectionPool(f"host={db.info.host} port={db.info.port} user={db.info.user} "
                                    f"password={db.info.password} dbname={db.info.dbname}", open=False) as pool:
            s = PassageSearch(pool, http, lambda: encode)
            return [await s.add_passages(ids[0], a, ids[1], c) for _ in range(times)]

    return asyncio.run(go())


def test_articles_are_fetched_once_and_embedded_when_there_is_an_encoder(db):
    asked = []

    def wikipedia(request):
        asked.append(request)
        return httpx.Response(200, text=PAGE) if request.url.path.endswith("Sfumato") else httpx.Response(404)

    first, second = search(db, wikipedia, times=2)
    assert first == second and len(asked) == 2
    assert first[0].passages == (f"Technique: {MODES} {LIST}",) and first[1].passages == ()
    assert "github.com" in asked[0].headers["user-agent"]

    def encode(texts):
        return np.array([[1.0] + [0.0] * 383 if "Leonardo" in t or t.startswith("Represent") else [0.0, 1.0] + [0.0] * 382
                         for t in texts], dtype=np.float32)

    [(sfumato, _)] = search(db, wikipedia, encode)
    assert len(asked) == 2  # still stored; only the vectors were missing
    assert sfumato.passages[0] == f"Technique: {MODES} {LIST}"
    assert db.execute("SELECT count(*), count(embedding) FROM article_passages").fetchone() == (4, 4)


def test_after_a_refusal_wikipedia_is_left_alone_and_the_summaries_are_used(db):
    asked = []

    def refuse(request):
        asked.append(request)
        return httpx.Response(429, headers={"retry-after": "60"})

    results = search(db, refuse, times=3)
    assert all(a.passages == c.passages == () for a, c in results)
    assert len(asked) <= 2  # the two that were already on their way


def test_sign_test():
    assert sign_test(0, 0) == sign_test(5, 5) == 1
    assert round(sign_test(9, 1), 4) == 0.0215
