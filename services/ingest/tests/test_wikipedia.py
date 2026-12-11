from tangent_ingest.wikipedia import to_node

SAMPLE = {
    "title": "Silk Road",
    "pageid": 27828,
    "wikibase_item": "Q36288",
    "description": "Ancient Eurasian trade network",
    "extract": "The Silk Road was a network of Eurasian trade routes...",
    "thumbnail": {"source": "https://upload.wikimedia.org/example.jpg"},
    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Silk_Road"}},
}


def test_to_node_maps_fields_and_license():
    node = to_node(SAMPLE)
    assert node.key == "wikipedia:27828"
    assert node.topic == "raw.content.wikipedia"
    assert node.qids == ["Q36288"]
    assert node.license == "CC BY-SA 4.0"
    assert str(node.media_url).endswith("example.jpg")
    assert node.description == "Ancient Eurasian trade network"


def test_to_node_without_thumbnail_or_qid():
    node = to_node({k: v for k, v in SAMPLE.items() if k not in ("thumbnail", "wikibase_item")})
    assert node.media_url is None
    assert node.qids == []
