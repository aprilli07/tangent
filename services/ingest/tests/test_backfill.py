import json

from tangent_ingest.backfill import Checkpoint, lead_paragraph, parse_batch, state_file


def page(title, pageid, extract="A long enough lead paragraph. " * 8, **extra):
    return {"title": title, "pageid": pageid, "extract": extract,
            "fullurl": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}", **extra}


def test_parse_batch_maps_pages_and_reports_misses():
    data = {"query": {
        "normalized": [{"from": "silk road", "to": "Silk road"}],
        "redirects": [{"from": "USA", "to": "United States"}],
        "pages": [
            page("Silk Road", 27828, thumbnail={"source": "https://x/s.jpg"},
                 pageprops={"wikibase_item": "Q36288", "wikibase-shortdesc": "Ancient trade network"}),
            page("United States", 3434750),
            {"title": "Nope", "missing": True},
            page("Empty", 9, extract=""),
        ],
    }}
    nodes, missed = parse_batch(["Silk Road", "USA", "Nope", "Empty"], data)
    assert [n.title for n in nodes] == ["Silk Road"]
    assert nodes[0].qids == ["Q36288"] and str(nodes[0].media_url) == "https://x/s.jpg"
    assert nodes[0].key == "wikipedia:27828"
    assert nodes[0].description == "Ancient trade network"
    # a redirect would land on a different article than the concept, so it is a miss, not a wrong write
    assert missed == ["USA", "Nope", "Empty"]


def test_lead_paragraph_trims_short_first_line_and_caps_length():
    assert lead_paragraph("Short.\n\nSecond paragraph.\nThird.") == "Short. Second paragraph."
    long = lead_paragraph("word " * 1000)
    assert len(long) <= 1501 and long.endswith("…")
    assert lead_paragraph("") is None and lead_paragraph(None) is None


def test_checkpoint_round_trip(tmp_path):
    path = tmp_path / "state.json"
    Checkpoint(last_id=1000, sent=980, missing=20).save(path)
    loaded = Checkpoint.load(path)
    assert (loaded.last_id, loaded.sent, loaded.missing) == (1000, 980, 20)
    assert json.loads(path.read_text())["last_id"] == 1000
    assert Checkpoint.load(tmp_path / "absent.json").last_id == 0


def test_lead_paragraph_tidies_stripped_markup():
    raw = 'Abdul El-Sayed (  el-SAY-id; born 1984) is an American  politician. Paris ( ; French) is () big .'
    assert lead_paragraph(raw) == (
        "Abdul El-Sayed (el-SAY-id; born 1984) is an American politician. Paris (French) is big."
    )


def test_each_mode_keeps_its_own_checkpoint():
    assert state_file("summary").name == "backfill-wikipedia.json"  # unchanged, so old runs resume
    assert state_file("description").name == "backfill-wikipedia-description.json"
