import asyncio
import json
from decimal import Decimal

import numpy as np

from tangent_ml.linker import llm as llm_mod
from tangent_ml.linker.index import ConceptIndex, base_title, singulars, words
from tangent_ml.linker.link import Item, Link, decide, item_from_node, person_name
from tangent_ml.linker.worker import Stats, link_batch

AXES = {"music": 0, "film": 1, "planet": 2, "chemistry": 3, "art": 4, "noise": 5}


def vec(**weights):
    v = np.zeros(8, dtype=np.float32)
    for axis, w in weights.items():
        v[AXES[axis]] = w
    return v / np.linalg.norm(v)


CONCEPTS = [  # (id, title, qid, category, pageviews, vector)
    (1, "Mercury (planet)", "Q308", "planet", 900, vec(planet=1)),
    (2, "Freddie Mercury", "Q15869", "singer", 950, vec(music=1)),
    (3, "Mercury (element)", "Q925", None, 500, vec(chemistry=1)),
    (4, "Gladiator (2000 film)", "Q128518", "film", 800, vec(film=1)),
    (5, "Gladiator II", "Q105031", "film", 700, vec(film=1, noise=0.3)),
    (6, "Warfarin", "Q407431", None, 100, vec(chemistry=1, noise=0.5)),
    (7, "Eadweard Muybridge", "Q190627", "photographer", 300, vec(art=1)),
    (8, "Ciliate", "Q101", None, 50, vec(planet=0.2, chemistry=1)),
    (9, "Blood", "Q7873", None, 900, vec(chemistry=0.7, noise=1)),
    (10, "Khan Academy", "Q1092486", "organization", 400, vec(chemistry=0.5, music=0.5)),
]


def index():
    return ConceptIndex.build([c[:5] for c in CONCEPTS], [(2, "Farrokh Bulsara")], np.stack([c[5] for c in CONCEPTS]))


def links(item, v):
    return [link.title for link in decide(item, v, index()).links]


def methods(item, v):
    return {link.title: link.method for link in decide(item, v, index()).links}


def test_words_and_names():
    assert words("Beyoncé’s Tour!") == ("beyonce", "tour")
    assert base_title("Mercury (planet)") == "Mercury"
    assert singulars("ciliates") == ["ciliate"] and singulars("studies") == ["study"] and singulars("glass") == []
    assert person_name("Muybridge, Eadweard") == "Eadweard Muybridge"
    assert person_name("Smith, 1850-1920") == "Smith, 1850-1920"


def test_a_shared_name_goes_to_the_closest_meaning():
    assert links(Item("youtube", "a", "Mercury live at Wembley"), vec(music=1)) == ["Freddie Mercury"]
    assert links(Item("youtube", "b", "Mercury: the smallest planet"), vec(planet=1)) == ["Mercury (planet)"]


def test_aliases_plurals_and_rare_words():
    assert links(Item("youtube", "c", "Farrokh Bulsara before Queen"), vec(music=1)) == ["Freddie Mercury"]
    assert methods(Item("youtube", "d", "The chaotic life of ciliates"), vec(chemistry=1))["Ciliate"] == "rare-word"
    assert "Warfarin" in links(Item("openalex", "e", "Estimating the warfarin dose"), vec(chemistry=1, noise=0.4))


def test_a_shorter_name_inside_a_longer_one_and_the_channel_do_not_count():
    item = Item("youtube", "f", "Gladiator II featurette | Khan Academy", publisher="Khan Academy")
    found = methods(item, vec(film=1, noise=0.3))
    assert found["Gladiator II"] == "title" and found.get("Gladiator (2000 film)") == "embedding"
    assert "Khan Academy" not in methods(item, vec(chemistry=0.5, music=0.5, film=0.1)) or \
        methods(item, vec(chemistry=0.5, music=0.5, film=0.1))["Khan Academy"] == "embedding"
    assert methods(Item("youtube", "g", "Khan Academy explains"), vec(chemistry=0.5, music=0.5))["Khan Academy"] \
        == "title"


def test_a_common_word_needs_meaning_behind_it():
    assert "Blood" not in links(Item("smithsonian", "h", "Blood and Meat"), vec(art=1, noise=0.3))


def test_sources_map_to_names_tags_and_hints():
    met = item_from_node({"source": "met", "external_id": "1", "title": "Plate 12", "meta": {
        "artist": "Rembrandt", "tags": ["Cypresses"],
        "qid_hints": [{"qid": "Q5598", "role": "artist"}, {"qid": "Q1", "role": "tag"}]}})
    assert met.names == ["Rembrandt"] and met.hints == [("Q5598", "curated"), ("Q1", "tag")]
    paper = item_from_node({"source": "openalex", "external_id": "W1", "title": "T", "summary": "Abstract", "meta": {
        "topic": "Sepsis", "qid_hints": [{"qid": "Q11190", "level": 0}, {"qid": "Q183134", "level": 2}]}})
    assert paper.hints == [("Q183134", "tag")] and paper.tags == ["Sepsis"] and paper.text == "Abstract"
    video = item_from_node({"source": "youtube", "external_id": "v", "title": "T", "meta": {
        "channel": "Vsauce", "video_tags": ["physics"], "video_description": "See https://x.y now"}})
    assert video.publisher == "Vsauce"
    assert "https" not in video.embedding_text()


def test_curated_hints_link_by_qid():
    item = Item("met", "2", "Animal Locomotion, Plate 1", hints=[("Q190627", "curated")])
    assert links(item, vec(art=1, noise=0.5)) == ["Eadweard Muybridge"]


def test_link_batch_skips_wikipedia_and_unreadable_messages():
    stats = Stats()
    values = [json.dumps({"source": "youtube", "external_id": "v1", "title": "Mercury live", "meta": {}}).encode(),
              json.dumps({"source": "wikipedia", "external_id": "1", "title": "X"}).encode(), b"not json"]
    out = link_batch(values, index(), lambda texts: np.stack([vec(music=1)] * len(texts)), stats=stats)
    assert [k for k, _ in out] == ["youtube:v1"]
    assert [link["concept_id"] for link in out[0][1]["links"]] == [2]
    assert stats.items == 1 and stats.bad == 1 and stats.linked == 1


def test_llm_prompt_and_answers():
    cands = [Link(1, "Mercury (planet)", 0.4, "title-word", 0.67), Link(3, "Mercury (element)", 0.4, "tag", 0.66)]
    text = llm_mod.prompt(Item("met", "x", "Thermometer", text="See https://x.y/z now"), cands, {3: "chemical element"})
    assert "https" not in text and "See now" in text
    assert "2. Mercury (element) (chemical element)" in text
    assert [link.title for link in llm_mod.parse('```json\n{"about": [2]}\n```', cands)] == ["Mercury (element)"]
    assert llm_mod.parse("no idea", cands) == [] and llm_mod.parse('{"about": []}', cands) == []

    class Fake:
        async def complete(self, messages, params):
            return type("C", (), {"text": '{"about": [1]}', "cost_usd": Decimal("0.00003")})()

    linker = llm_mod.LlmLinker(Fake(), {})
    picked = asyncio.run(linker.choose(Item("met", "x", "T"), cands))
    assert [link.method for link in picked] == ["llm"] and linker.calls == 1


def test_a_channels_own_branding_is_ignored():
    from tangent_ml.linker.branding import learn

    titles = {"Queen Live": [f"Mercury live, night {i}" for i in range(15)] + [f"Encore {i}" for i in range(10)],
              "Tiny": ["Mercury live"] * 5}
    branding = learn(titles, index())
    assert branding["Queen Live"] == {("mercury",)} and "Tiny" not in branding
    item = Item("youtube", "z", "Mercury live, night 99", publisher="Queen Live", branding=branding["Queen Live"])
    assert methods(item, vec(music=1)).get("Freddie Mercury") == "embedding"  # not "title-word"


def test_video_tags_are_not_used():
    video = item_from_node({"source": "youtube", "external_id": "v", "title": "T", "meta": {"video_tags": ["Netflix"]}})
    assert video.tags == []


def test_ask_llm_adds_near_misses_up_to_the_cap():
    import asyncio

    from tangent_ml.linker.link import Decision, Item, Link
    from tangent_ml.linker.worker import ask_llm

    class Yes:
        async def choose(self, item, candidates):
            return [Link(c.concept_id, c.title, 0.5, "llm", c.similarity) for c in candidates]

    def link(i):
        return Link(i, f"c{i}", 0.9, "title", 0.8)

    item = Item("youtube", "v", "t")
    full = Decision([link(1), link(2), link(3)], [link(4)])  # already at MAX_LINKS: not asked
    some = Decision([link(1)], [link(5), link(6), link(7)])  # linked items are asked too, up to the cap
    none = Decision([], [])
    asyncio.run(ask_llm(Yes(), [item] * 3, [full, some, none]))
    assert [x.concept_id for x in full.links] == [1, 2, 3]
    assert [x.concept_id for x in some.links] == [1, 5, 6]
    assert none.links == []
