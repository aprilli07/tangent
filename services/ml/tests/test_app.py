from fastapi.testclient import TestClient

from tangent_ml.bridges import ConceptText, build_messages
from tangent_ml.main import app


def test_health():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_bridge_prompt_contains_both_sources():
    a = ConceptText("Silk Road", "A network of trade routes...", "https://en.wikipedia.org/wiki/Silk_Road")
    b = ConceptText("Caravanserai", "A roadside inn...", "https://en.wikipedia.org/wiki/Caravanserai")
    messages = build_messages(a, b)
    assert messages[0]["role"] == "system"
    assert "40 words" in messages[0]["content"]
    assert "NO_CONNECTION" in messages[0]["content"]
    assert "Silk Road" in messages[1]["content"] and "Caravanserai" in messages[1]["content"]
