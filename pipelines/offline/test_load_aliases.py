from load_aliases import aliases_of, user_agent


def test_aliases_drop_the_title_blanks_and_long_ones():
    names = ["John F. Kennedy", "JFK", "  Jack  Kennedy ", " ", "x" * 300]
    assert aliases_of(names, "John F. Kennedy") == {"JFK", "Jack Kennedy"}
    assert aliases_of([], "Anything") == set()


def test_placeholder_user_agent_counts_as_unset(monkeypatch):
    monkeypatch.setenv("WIKIMEDIA_USER_AGENT", "TangentDev/0.1 (set-your-contact-here)")
    assert "github.com" in user_agent()
    monkeypatch.setenv("WIKIMEDIA_USER_AGENT", "App/1 (https://example.org)")
    assert user_agent() == "App/1 (https://example.org)"
