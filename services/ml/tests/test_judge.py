import json

import httpx
import pytest
from test_bridges import llm, reply, run

from tangent_ml import judge as j
from tangent_ml.bridges import ConceptText
from tangent_ml.eval_bridges import kappa

A = ConceptText("Silk Road", "A network of trade routes linking East and West.", "u1")
B = ConceptText("Parthian Empire", "An Iranian empire that controlled the Silk Road trade.", "u2")


@pytest.mark.parametrize(("text", "faithful", "claims"), [
    ('{"unsupported_claims": [], "faithful": true, "explains_link": true}', True, []),
    ('```json\n{"unsupported_claims": ["founded in 247 BC"], "faithful": false, "explains_link": true}\n```',
     False, ["founded in 247 BC"]),
    # the claims list decides, not the flag
    ('{"unsupported_claims": ["x"], "faithful": true, "explains_link": true}', False, ["x"]),
    ('{"unsupported_claims": ["  "], "faithful": false}', True, []),
])
def test_parse_verdict(text, faithful, claims):
    ok, _, found = j.parse_verdict(text)
    assert (ok, found) == (faithful, claims)


def test_parse_verdict_without_json_raises():
    with pytest.raises(ValueError):
        j.parse_verdict("I think it is fine.")


def test_judge_uses_its_own_model_and_drops_temperature():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=reply('{"unsupported_claims": [], "faithful": true, "explains_link": false}'))

    v = run(j.judge(llm(handler), A, B, "The Parthian Empire controlled Silk Road trade."))
    assert v.faithful and not v.explains_link and v.cost_usd is not None
    assert seen["model"] == j.JUDGE_MODEL and "temperature" not in seen
    assert seen["response_format"] == {"type": "json_object"} and seen["usage"] == {"include": True}
    assert "Passage A (Silk Road)" in seen["messages"][1]["content"]


def test_kappa():
    assert kappa([(True, True), (False, False)] * 5) == 1.0
    assert kappa([(True, True)] * 8 + [(False, True)] * 2) == 0.0  # judge always says yes: no skill
