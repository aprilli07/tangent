import argparse

import pytest

from tangent_ingest.connector import Skip
from tangent_ingest.sources.wikipedia import WikipediaConnector, lead_paragraph, maxlag_wait, to_records


def connector(**overrides):
    args = {"missing": "summary", "titles": None, "concurrency": 4, "page": 1000, **overrides}
    return WikipediaConnector(argparse.Namespace(**args))


def normalize_all(records):
    c, nodes, skipped = connector(), [], []
    for r in records:
        try:
            nodes.append(c.normalize(r))
        except Skip as s:
            skipped.append((r[0], s.reason))
    return nodes, skipped


def page(title, pageid, extract="A long enough lead paragraph. " * 8, **extra):
    return {"title": title, "pageid": pageid, "extract": extract,
            "fullurl": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}", **extra}


def test_records_map_pages_and_say_why_others_are_skipped():
    data = {"query": {
        "normalized": [{"from": "silk road", "to": "Silk road"}],
        "redirects": [{"from": "USA", "to": "United States"}],
        "pages": [
            page("Silk Road", 27828, thumbnail={"source": "https://x/s.jpg"},
                 pageprops={"wikibase_item": "Q36288", "wikibase-shortdesc": "Ancient trade network"}),
            page("United States", 3434750),
            {"title": "Nope", "missing": True},
            page("Empty", 9, extract=""),
            page("Silk road", 27828),
        ],
    }}
    nodes, skipped = normalize_all(to_records(["Silk Road", "USA", "Nope", "Empty", "silk road"], data))
    assert [n.title for n in nodes] == ["Silk Road"]
    assert nodes[0].qids == ["Q36288"] and str(nodes[0].media_url) == "https://x/s.jpg"
    assert nodes[0].key == "wikipedia:27828"
    assert nodes[0].description == "Ancient trade network"
    # a redirect or a normalized title would land on a different row than the concept's: skip, don't write
    assert skipped == [("USA", "redirect"), ("Nope", "missing"), ("Empty", "no summary"),
                       ("silk road", "title differs")]


def test_lead_paragraph_trims_short_first_line_and_caps_length():
    assert lead_paragraph("Short.\n\nSecond paragraph.\nThird.") == "Short. Second paragraph."
    long = lead_paragraph("word " * 1000)
    assert len(long) <= 1501 and long.endswith("…")
    assert lead_paragraph("") is None and lead_paragraph(None) is None


def test_lead_paragraph_tidies_stripped_markup():
    raw = 'Abdul El-Sayed (  el-SAY-id; born 1984) is an American  politician. Paris ( ; French) is () big .'
    assert lead_paragraph(raw) == (
        "Abdul El-Sayed (el-SAY-id; born 1984) is an American politician. Paris (French) is big."
    )


def test_each_mode_keeps_its_own_checkpoint():
    # the pre-2.1 file names, so an interrupted backfill still resumes
    assert connector().checkpoint_name() == "backfill-wikipedia"
    assert connector(missing="description").checkpoint_name() == "backfill-wikipedia-description"
    assert connector(titles=["Silk Road"]).checkpoint_name() is None


@pytest.mark.parametrize(("body", "wait"), [({"error": {"code": "maxlag"}}, 5.0), ({"query": {}}, None)])
def test_maxlag_answers_are_retried(body, wait):
    assert maxlag_wait(body) == wait
