import argparse
import asyncio

import httpx
import pytest

from tangent_ingest.connector import Http, Metrics, RateLimiter, Skip
from tangent_ingest.sources.openalex import (
    OpenAlexConnector,
    abstract,
    clean_title,
    describe_paper,
    short_id,
)


def work(**overrides):
    base = {
        "id": "https://openalex.org/W42",
        "display_name": "Long <i>Short-Term</i> Memory &amp; you",
        "publication_year": 1997,
        "type": "article",
        "cited_by_count": 138273,
        "doi": "https://doi.org/10.1162/neco.1997.9.8.1735",
        "authorships": [{"author": {"display_name": "Sepp Hochreiter"}},
                        {"author": {"display_name": "Jürgen Schmidhuber"}}],
        "primary_location": {"source": {"display_name": "Neural Computation"}},
        "best_oa_location": {"license": "cc-by", "landing_page_url": "https://example.org/lstm"},
        "open_access": {"oa_url": "https://example.org/lstm.pdf"},
        "primary_topic": {"display_name": "Neural Networks", "subfield": {"display_name": "AI"},
                          "field": {"display_name": "Computer Science"}, "domain": {"display_name": "Physical Sciences"}},
        "concepts": [
            {"wikidata": "https://www.wikidata.org/wiki/Q18599", "display_name": "Short-term memory",
             "score": 0.49, "level": 4},
            {"wikidata": "https://www.wikidata.org/wiki/Q395", "display_name": "Mathematics", "score": 0.2, "level": 0},
        ],
        "abstract_inverted_index": {"Learning": [0], "to": [1], "store": [2], "information": [3]},
    }
    return {**base, **overrides}


def connector(per_area=100):
    return OpenAlexConnector(argparse.Namespace(per_area=per_area))


def test_normalize_keeps_open_abstracts_facts_and_qid_hints():
    node = connector().normalize(work())
    assert node.key == "openalex:W42" and node.topic == "raw.content.openalex" and node.kind == "paper"
    assert node.title == "Long Short-Term Memory & you"
    assert node.summary == "Learning to store information" and node.license == "CC BY"
    assert node.description == (
        "Article (1997) by Sepp Hochreiter and Jürgen Schmidhuber in Neural Computation, cited 138,273 times"
    )
    assert str(node.url) == "https://doi.org/10.1162/neco.1997.9.8.1735"
    assert node.attribution == "Sepp Hochreiter and Jürgen Schmidhuber, Neural Computation, 1997"
    assert node.qids == []  # hints only: the linker decides
    assert node.meta["qid_hints"] == [{"qid": "Q18599", "name": "Short-term memory", "score": 0.49, "level": 4}]
    assert node.meta["year"] == 1997 and node.meta["field"] == "Computer Science"


@pytest.mark.parametrize("license_", [None, "cc-by-nc-nd", "other-oa"])
def test_abstracts_without_an_open_license_are_left_out(license_):
    node = connector().normalize(work(best_oa_location={"license": license_} if license_ else None))
    assert node.summary is None and node.license is None
    assert node.description.startswith("Article (1997)")


def test_papers_without_a_doi_link_to_open_access_or_openalex():
    assert str(connector().normalize(work(doi=None)).url) == "https://example.org/lstm"
    assert str(connector().normalize(work(doi=None, best_oa_location=None)).url) == "https://openalex.org/W42"


def test_untitled_works_are_skipped():
    with pytest.raises(Skip, match="no title"):
        connector().normalize(work(display_name="<i></i>"))


def test_helpers():
    assert abstract({"b": [1], "a": [0, 2]}) == "a b a"
    assert abstract(None) is None
    long = abstract({f"w{i}": [i] for i in range(1000)})
    assert len(long) <= 1501 and long.endswith("…")
    assert clean_title("  <b>E. coli</b>  &lt;3 ") == "E. coli <3"
    assert short_id("https://www.wikidata.org/wiki/Q42") == "Q42"
    assert describe_paper(None, None, ["A", "B", "C"], None, 5) == "Paper by A et al., cited 5 times"


def test_pages_walk_subfields_in_order_and_end_on_the_last():
    seen = []

    def handler(req):
        if req.url.path == "/subfields":
            page = int(req.url.params["page"])
            results = [[{"id": "https://openalex.org/subfields/1702"}, {"id": "https://openalex.org/subfields/205"}],
                       [{"id": "https://openalex.org/subfields/3300"}]][page - 1]
            return httpx.Response(200, json={"meta": {"count": 3}, "results": results})
        seen.append((req.url.params["filter"].split(",")[0], req.url.params["per-page"]))
        return httpx.Response(200, json={"results": [work()]})

    async def no_wait():
        return None

    async def go():
        limiter = RateLimiter(1000)
        limiter.wait = no_wait
        c = connector(per_area=50)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            c.http = Http(client, limiter, Metrics())
            await c.open()
            pages, cursor = [], None
            while True:
                page = await c.fetch_page(cursor, c.page_size)
                pages.append(page.next_cursor)
                if page.next_cursor is None:
                    return c.subfields, pages
                cursor = page.next_cursor

    subfields, cursors = asyncio.run(go())
    assert subfields == ["205", "1702", "3300"]  # numeric order, both listing pages
    assert cursors == ["205", "1702", None]
    assert seen == [("primary_topic.subfield.id:205", "50"), ("primary_topic.subfield.id:1702", "50"),
                    ("primary_topic.subfield.id:3300", "50")]
