import pytest

from graph_hygiene import ConceptStats, category, classify, looks_like_bot_traffic


def c(title, visits=100_000, direct=10_000, onward=30_000, summary=True):
    return ConceptStats(1, title, visits, direct, onward, summary)


@pytest.mark.parametrize("title", [
    "List of highest-grossing Indian films", "Lists of animals", "Index of physics articles",
])
def test_lists(title):
    assert classify(c(title)) == "list"


@pytest.mark.parametrize("title", [
    "1066", "44 BC", "1990s", "21st century", "3rd millennium BC", "2026 in film",
    "Deaths in 2026", "March 2026", "March 15",
])
def test_dates(title):
    assert classify(c(title)) == "date"


@pytest.mark.parametrize("title", [
    "1989 (album)", "2012 (film)", "Silk Road", "1917 (2019 film)", "March of the Penguins",
    "Listening", "The 1975", "Outline of physics", "Timeline of the far future", "Mayday Parade",
])
def test_real_concepts_are_kept(title):
    assert classify(c(title)) is None


def test_adult_topics_are_excluded():
    assert classify(ConceptStats(1, "Hentai", 9, 1, 1, True, "Anime and manga pornography", adult=True)) == "adult"


def test_bot_traffic_needs_both_signals_and_enough_visits():
    # Ansel Adams this month: 99% no-referrer visits, 0.3% clicked onward
    ansel = c("Ansel Adams", visits=2_780_623, direct=2_752_817, onward=8_342)
    assert looks_like_bot_traffic(ansel)
    assert classify(ansel) is None  # the visits are fake, the topic is not: it stays usable
    # ChatGPT: few click onward, but visitors come from search, not from nowhere
    assert not looks_like_bot_traffic(c("ChatGPT", visits=1_595_507, direct=175_506, onward=62_225))
    # Mostly direct but people do click onward: a real page bookmarked or linked from apps
    assert not looks_like_bot_traffic(c("Some Page", visits=100_000, direct=70_000, onward=20_000))
    # Too few visits to judge, or no stats yet
    assert not looks_like_bot_traffic(c("Tiny Page", visits=1_000, direct=990, onward=0))
    assert not looks_like_bot_traffic(ConceptStats(1, "Old Row", None, None, None, True))


def test_missing_summary_and_missing_stats():
    assert classify(c("Peaky Blinders (TV series)", summary=False)) == "no_summary"
    assert classify(ConceptStats(1, "Old Row", None, None, None, True)) is None


@pytest.mark.parametrize(("description", "expected"), [
    ("2008 studio album by Taylor Swift", "album"),
    ("Compilation album by Taylor Swift", "album"),
    ("Sultan of the Ottoman Empire from 1362 to 1389", "sultan"),
    ("Emperor of China from 1402 to 1424", "emperor"),
    ("Multi-sport event in St. Louis, Missouri, US", "event"),
    ("Clade of dinosaurs", "clade"),
    ("German musician (1719–1787), W. A. Mozart's father", "musician"),
    ("American actress (born 1997)", "actor"),
    ("American actor and comedian (born 1975)", "actor"),
    ("American football player (born 1999)", "player"),
    ("Spanish footballer (born 2007)", "player"),
    ("2022 American crime drama television series", "series"),
    ("Social media platform owned by Meta", "platform"),
    ("Day honouring war military casualties", "day"),
    ("Active galactic nucleus (AGN) containing a supermassive black hole", "nucleus"),
    ("Imperial dynasty of China (1368–1644)", "dynasty"),
    ("Country in East Asia", "country"),
    ("2026 video game", "game"),
    ("English singer-songwriter (1963–2016)", "singer"),
    ("Australian retired actor (born 1939)", "actor"),
    ("2007 Christmas EP by Taylor Swift", "album"),
    ("Country primarily in North America", "country"),
    ("Large landmass identified by convention", "landmass"),
])
def test_category_is_the_head_noun(description, expected):
    assert category(description) == expected


@pytest.mark.parametrize("description", [None, "", "  ", "1999", "(born 1960)"])
def test_no_category_without_a_description(description):
    assert category(description) is None
