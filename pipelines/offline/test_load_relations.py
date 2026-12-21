from load_relations import PROPERTIES, fetch, parse

P = "http://www.wikidata.org/prop/direct/"
Q = "http://www.wikidata.org/entity/"


def test_parse_keeps_items_and_drops_unknown_values():
    text = (f"s,p,o\r\n{Q}Q859,{P}P1066,{Q}Q913\r\n"
            f"{Q}Q1,{P}P50,http://www.wikidata.org/.well-known/genid/abc\r\n{Q}Q2,{P}P50\r\n")
    assert parse(text) == [("Q859", "P1066", "Q913")]
    assert parse("") == []


class Service:
    """Times out on more than two items, like the query service on a heavy batch."""

    def __init__(self):
        self.sizes = []

    def post(self, url, data, headers):
        import httpx
        qids = [w[3:] for w in data["query"].split() if w.startswith("wd:")]
        self.sizes.append(len(qids))
        body = "s,p,o\r\n" + "".join(f"{Q}{q},{P}P361,{Q}Q9\r\n" for q in qids)
        if len(qids) > 2:
            body = body[:40] + "\njava.util.concurrent.TimeoutException\n\tat java.base..."
        return httpx.Response(200, text=body, request=httpx.Request("POST", url))


def test_a_cut_off_answer_is_asked_again_in_halves():
    service = Service()
    facts = fetch(service, ["Q1", "Q2", "Q3", "Q4"])
    assert service.sizes == [4, 2, 2]
    assert [s for s, _, _ in facts] == ["Q1", "Q2", "Q3", "Q4"]


def test_the_plan_s_relations_are_included_with_sane_strengths():
    assert {"P737", "P361", "P131"} <= PROPERTIES.keys()  # influenced by, part of, located in
    assert all(0 < strength <= 1 for _, strength in PROPERTIES.values())
