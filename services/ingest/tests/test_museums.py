import argparse
import asyncio
import copy
import os

import httpx
import pytest

from tangent_ingest.__main__ import load_env
from tangent_ingest.connector import Fatal, Http, Metrics, RateLimiter, Skip
from tangent_ingest.sources.met import MetConnector
from tangent_ingest.sources.smithsonian import MUSEUMS, SmithsonianConnector, maker_name
from tangent_ingest.sources.wikipedia import WikipediaConnector

WHEAT_FIELD = {
    "objectID": 436535, "isHighlight": True, "isPublicDomain": True, "title": "Wheat Field with Cypresses",
    "primaryImage": "https://images.metmuseum.org/original.jpg",
    "primaryImageSmall": "https://images.metmuseum.org/small.jpg",
    "objectName": "Painting", "objectDate": "1889", "artistDisplayName": "Vincent van Gogh", "culture": "",
    "medium": "Oil on canvas", "department": "European Paintings",
    "objectURL": "https://www.metmuseum.org/art/collection/search/436535",
    "objectWikidata_URL": "https://www.wikidata.org/wiki/Q18689458",
    "artistWikidata_URL": "https://www.wikidata.org/wiki/Q5582",
    "tags": [{"term": "Cypresses", "Wikidata_URL": "https://www.wikidata.org/wiki/Q146911"}],
}

JACKET = {
    "id": "ld1-1", "title": "Jacket worn by <I>Kurtis Blow</I>", "unitCode": "NMAAHC",
    "content": {
        "descriptiveNonRepeating": {
            "record_ID": "nmaahc_2011.51.11", "record_link": "https://nmaahc.si.edu/object/nmaahc_2011.51.11",
            "metadata_usage": {"access": "CC0"},
            "online_media": {"media": [
                {"type": "Images", "usage": {"access": "Usage conditions apply"}, "content": "https://x/no.jpg"},
                {"type": "Images", "usage": {"access": "CC0"},
                 "content": "https://ids.si.edu/ids/deliveryService?id=NMAAHC-1"},
            ]},
        },
        "freetext": {
            "date": [{"label": "Date", "content": "n.d."}],
            "name": [{"label": "Subject of", "content": "Kurtis Blow"},
                     {"label": "Created by", "content": "Jane Maker, American, born 1950"}],
            "objectType": [{"label": "Type", "content": "jackets (garments)"}],
            "physicalDescription": [{"label": "Medium", "content": "Leather"}],
            "notes": [{"label": "Cataloging Notes", "content": "Housekeeping text that is long enough to be picked."},
                      {"label": "Description", "content": "A black and red leather jacket worn on stage."}],
        },
        "indexedStructured": {"topic": ["Hip-hop"]},
    },
}


def met(per_department=2):
    return MetConnector(argparse.Namespace(per_department=per_department))


def with_mock(connector, handler):
    async def no_wait():
        return None

    limiter = RateLimiter(1000)
    limiter.wait = no_wait
    connector.http = Http(httpx.AsyncClient(transport=httpx.MockTransport(handler)), limiter, Metrics(), attempts=1)
    return connector


def all_pages(connector, size):
    async def go():
        await connector.open()
        pages, cursor = [], None
        while True:
            page = await connector.fetch_page(cursor, size)
            pages.append(page)
            if page.next_cursor is None:
                return pages
            cursor = page.next_cursor

    return asyncio.run(go())


def test_met_object_becomes_a_cc0_node_with_hints():
    node = met().normalize((436535, WHEAT_FIELD, None))
    assert node.topic == "raw.content.met" and node.key == "met:436535" and node.kind == "object"
    assert node.description == "Painting (1889), Vincent van Gogh, oil on canvas"
    assert str(node.media_url).endswith("small.jpg") and node.license == "CC0"
    assert node.attribution == "Vincent van Gogh, The Metropolitan Museum of Art"
    assert [(h["qid"], h["role"]) for h in node.meta["qid_hints"]] == [
        ("Q18689458", "object"), ("Q5582", "artist"), ("Q146911", "tag")]


@pytest.mark.parametrize(("change", "reason"), [
    ({"isPublicDomain": False}, "not public domain"),
    ({"primaryImage": "", "primaryImageSmall": ""}, "no image"),
    ({"title": "", "objectName": ""}, "no title"),
])
def test_met_skips_what_cannot_be_shown(change, reason):
    with pytest.raises(Skip, match=reason):
        met().normalize((1, {**WHEAT_FIELD, **change}, None))


def test_met_walks_highlights_then_a_stable_sample_of_each_department():
    def handler(req):
        path, q = req.url.path, req.url.params
        if path.endswith("/departments"):
            return httpx.Response(200, json={"departments": [{"departmentId": 4}, {"departmentId": 1}]})
        if path.endswith("/search"):
            ids = [7, 8, 9] if q["isHighlight"] == "true" else [int(q["departmentId"]) * 100 + i for i in range(50)]
            return httpx.Response(200, json={"total": len(ids), "objectIDs": ids})
        object_id = int(path.rsplit("/", 1)[-1])
        return httpx.Response(404) if object_id == 8 else httpx.Response(200, json={"objectID": object_id})

    pages = all_pages(with_mock(met(), handler), size=2)
    assert [p.next_cursor for p in pages] == ["0:2", "1:0", "4:0", None]
    assert [r[0] for r in pages[0].records + pages[1].records] == [7, 8, 9]
    assert pages[0].records[1] == (8, None, "not found")  # one missing object doesn't stop the run
    again = all_pages(with_mock(met(), handler), size=2)
    assert [r[0] for r in again[2].records] == [r[0] for r in pages[2].records]
    assert all(100 <= r[0] < 150 for r in pages[2].records)


def smithsonian():
    return SmithsonianConnector(argparse.Namespace())


def test_smithsonian_object_uses_its_cc0_image_and_the_curators_text():
    node = smithsonian().normalize(JACKET)
    assert node.key == "smithsonian:nmaahc_2011.51.11" and node.title == "Jacket worn by Kurtis Blow"
    assert node.summary == "A black and red leather jacket worn on stage."
    assert node.description == "Jackets (garments), Jane Maker, leather"  # no "n.d.", no biography
    assert str(node.media_url) == "https://ids.si.edu/ids/deliveryService?id=NMAAHC-1&max=800"
    assert node.attribution == "Smithsonian, National Museum of African American History and Culture"
    assert node.meta["depicts"] == ["Kurtis Blow"] and node.meta["topics"] == ["Hip-hop"]


def test_smithsonian_text_and_images_need_their_own_cc0():
    row = copy.deepcopy(JACKET)
    row["content"]["descriptiveNonRepeating"]["metadata_usage"] = {"access": "Usage conditions apply"}
    assert smithsonian().normalize(row).summary is None
    row["content"]["descriptiveNonRepeating"]["online_media"]["media"].pop()
    with pytest.raises(Skip, match="no CC0 image"):
        smithsonian().normalize(row)


def test_smithsonian_keeps_one_object_per_title_and_museum():
    c = smithsonian()
    c.normalize(JACKET)
    with pytest.raises(Skip, match="repeated title"):
        c.normalize(JACKET)
    c.normalize({**JACKET, "unitCode": "NMAH"})
    with pytest.raises(Skip, match="no title"):
        c.normalize({**JACKET, "title": "Untitled (Lily)"})


def test_smithsonian_moves_to_the_next_museum_when_one_runs_out():
    asked = []

    def handler(req):
        code = req.url.params["q"].rsplit(":", 1)[-1]
        start, rows = int(req.url.params["start"]), int(req.url.params["rows"])
        asked.append(code)
        left = max(0, min(rows, 3 - start))
        return httpx.Response(200, json={"response": {"rowCount": 3, "rows": [JACKET] * left}})

    pages = all_pages(with_mock(smithsonian(), handler), size=2)
    assert pages[0].next_cursor == "SAAM:2" and pages[1].next_cursor == "NPG:0"
    assert list(dict.fromkeys(asked)) == list(MUSEUMS) and pages[-1].next_cursor is None


def test_smithsonian_key_travels_in_a_header_and_is_required(monkeypatch):
    monkeypatch.setenv("SMITHSONIAN_API_KEY", "test-key")
    assert smithsonian().headers()["X-Api-Key"] == "test-key"
    monkeypatch.delenv("SMITHSONIAN_API_KEY")
    with pytest.raises(Fatal, match="SMITHSONIAN_API_KEY"):
        smithsonian().headers()


@pytest.mark.parametrize(("raw", "name"), [
    ("Gerrit Willemsz Horst, Dutch, born ca. 1612-died 1652", "Gerrit Willemsz Horst"),
    ("Alphonse Jongers, born Mezieres, France 1872-died Montreal 1945", "Alphonse Jongers"),
    ("McDonnell Aircraft Corp.", "McDonnell Aircraft Corp."),
    ("Unidentified", None), (None, None),
])
def test_maker_name(raw, name):
    assert maker_name(raw) == name


def test_env_file_fills_gaps_and_the_wikimedia_contact_stays_with_wikipedia(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# note\nT_SET=file\nT_NEW="quoted"\nT_EMPTY=\n')
    monkeypatch.setenv("T_SET", "shell")
    monkeypatch.setenv("T_NEW", "x")  # registers cleanup
    monkeypatch.delenv("T_NEW")
    load_env(env)
    assert (os.environ["T_SET"], os.environ["T_NEW"], os.environ.get("T_EMPTY")) == ("shell", "quoted", None)

    monkeypatch.delenv("INGEST_USER_AGENT", raising=False)
    wiki = WikipediaConnector(argparse.Namespace(page=1, titles=None, missing="summary"))
    monkeypatch.setenv("WIKIMEDIA_USER_AGENT", "App/1 (me@example.org)")
    assert wiki.headers()["User-Agent"] == "App/1 (me@example.org)"
    assert "example.org" not in met().headers()["User-Agent"]
    monkeypatch.setenv("WIKIMEDIA_USER_AGENT", "TangentDev/0.1 (set-your-contact-here)")
    assert "set-your" not in wiki.headers()["User-Agent"]
