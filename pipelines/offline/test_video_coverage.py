from video_coverage import match


def test_whole_phrases_only():
    found = match(["Cher", "Tom Hanks", "Beyoncé"], ["How to Teach: a teacher's guide", "Tom Hanks’s best roles",
                                                     "Beyonce's Homecoming", "Tom and Hanks"])
    assert dict(found) == {"Tom Hanks": ["Tom Hanks’s best roles"], "Beyoncé": ["Beyonce's Homecoming"]}


def test_a_disambiguated_title_needs_its_qualifier():
    found = match(["Hope (2026 film)", "Mercury (planet)"],
                  ["Finding hope", "Hope | Official Trailer", "The planet Mercury", "Freddie Mercury live"])
    assert dict(found) == {"Hope (2026 film)": ["Hope | Official Trailer"], "Mercury (planet)": ["The planet Mercury"]}
