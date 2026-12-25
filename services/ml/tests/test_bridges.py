import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from tangent_ml import bridges as b
from tangent_ml.main import app


def run(coro):
    return asyncio.run(coro)


def reply(text, prompt=600, completion=40, cost=0.000076):
    return {"choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "cost": cost}}


def llm(handler, key="sk-test"):
    """OpenRouter client whose HTTP calls go to `handler` instead of the network."""
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return b.OpenRouter(client, key, "test/model")


class MemoryStore:
    def __init__(self, concepts):
        self.concepts_by_id = concepts
        self.rows = {}

    async def cached(self, src_id, dst_id):
        row = self.rows.get((src_id, dst_id))
        return b.Bridge(src_id, dst_id, row["text"], row["model"], cached=True) if row else None

    async def concepts(self, ids):
        return {i: self.concepts_by_id[i] for i in ids if i in self.concepts_by_id}

    async def save(self, src_id, dst_id, text, citations, model, completion, check=None, version=b.PROMPT_VERSION):
        self.rows.setdefault((src_id, dst_id), {"text": text, "model": model, "citations": citations,
                                                "cost": completion.cost_usd, "check": check, "version": version})

    async def stats(self):
        return {"bridges": len(self.rows)}


CONCEPTS = {
    1: b.ConceptText("Silk Road", "A network of Eurasian trade routes.", b.wikipedia_url("Silk Road")),
    2: b.ConceptText("Caravanserai", "A roadside inn for travellers.", b.wikipedia_url("Caravanserai")),
}


@pytest.mark.parametrize(("raw", "expected"), [
    ("NO_CONNECTION", None),
    ("no_connection.", None),
    ("   ", None),
    ('"Caravans rested at caravanserais."', "Caravans rested at caravanserais."),
    ("Traders  on the\n Silk Road  slept here.", "Traders on the Silk Road slept here."),
    ('"Save Your Tears" is a single from *After Hours*.', '"Save Your Tears" is a single from After Hours.'),
    ("It is **very** old and _rare_.", "It is very old and rare."),
    ("A 5*3 grid stays as written.", "A 5*3 grid stays as written."),
])
def test_clean(raw, expected):
    assert b.clean(raw) == expected


def test_clean_cuts_far_overlong_replies_at_a_sentence():
    text = "One short sentence here. " + "word " * 80
    assert b.clean(text) == "One short sentence here."


def test_openrouter_sends_usage_request_and_reads_cost():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        assert request.headers["Authorization"] == "Bearer sk-test"
        return httpx.Response(200, json=reply("Caravans stopped at caravanserais."))

    out = run(llm(handler).complete([{"role": "user", "content": "x"}]))
    assert out.text == "Caravans stopped at caravanserais."
    assert (out.prompt_tokens, out.completion_tokens, out.cost_usd) == (600, 40, Decimal("0.000076"))
    assert seen["usage"] == {"include": True} and seen["model"] == "test/model" and seen["max_tokens"] == 160
    assert out.latency_ms >= 0


def test_openrouter_retries_rate_limits(monkeypatch):
    calls = []

    async def no_sleep(_):
        return None

    monkeypatch.setattr(b.asyncio, "sleep", no_sleep)

    def handler(request):
        calls.append(1)
        return httpx.Response(429) if len(calls) < 3 else httpx.Response(200, json=reply("ok"))

    assert run(llm(handler).complete([])).text == "ok"
    assert len(calls) == 3


@pytest.mark.parametrize("status", [401, 402, 403])
def test_openrouter_refusal_is_unavailable_not_retried(status):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(status)

    with pytest.raises(b.LlmUnavailable):
        run(llm(handler).complete([]))
    assert len(calls) == 1


def test_missing_key_never_calls_out():
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(b.LlmUnavailable, match="OPENROUTER_API_KEY"):
        run(llm(handler, key="").complete([]))


class Budget:
    def __init__(self, limit):
        self.limit, self.spent = Decimal(limit), []

    async def check(self):
        if sum(self.spent) >= self.limit:
            raise b.LlmUnavailable("spent")

    async def add(self, cost):
        self.spent.append(cost if cost is not None else Decimal(1))


def test_nothing_is_asked_once_the_budget_is_spent():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=reply("ok", cost=0.04))

    client = llm(handler)
    client.budget = Budget("0.08")
    run(client.complete([]))
    run(client.complete([]))
    with pytest.raises(b.LlmUnavailable, match="spent"):
        run(client.complete([]))
    assert len(calls) == 2 and client.budget.spent == [Decimal("0.04")] * 2


def test_a_timeout_counts_as_spending():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    client = llm(handler)
    client.budget = Budget(5)
    with pytest.raises(httpx.ReadTimeout):
        run(client.complete([]))
    assert client.budget.spent == [Decimal(1)]


def test_service_generates_once_then_serves_from_cache():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content)["messages"][1]["content"])
        return httpx.Response(200, json=reply("Silk Road traders slept in caravanserais."))

    store = MemoryStore(CONCEPTS)
    service = b.BridgeService(store, llm(handler))

    async def scenario():
        first = await service.get(1, 2)
        second = await service.get(1, 2)
        return first, second

    first, second = run(scenario())
    assert (first.cached, second.cached) == (False, True)
    assert first.text == second.text == "Silk Road traders slept in caravanserais."
    assert len(calls) == 1 and "Silk Road" in calls[0] and "Caravanserai" in calls[0]
    row = store.rows[(1, 2)]
    assert [c["title"] for c in row["citations"]] == ["Silk Road", "Caravanserai"]
    assert row["cost"] == Decimal("0.000076")


def test_concurrent_requests_share_one_llm_call():
    calls = []

    async def slow(request):
        calls.append(1)
        await asyncio.sleep(0.05)
        return httpx.Response(200, json=reply("Shared."))

    service = b.BridgeService(MemoryStore(CONCEPTS), llm(slow))

    async def scenario():
        return await asyncio.gather(*(service.get(1, 2) for _ in range(5)))

    results = run(scenario())
    assert {r.text for r in results} == {"Shared."}
    assert len(calls) == 1


def test_no_connection_is_cached_as_none():
    store = MemoryStore(CONCEPTS)
    service = b.BridgeService(store, llm(lambda r: httpx.Response(200, json=reply("NO_CONNECTION"))))
    bridge = run(service.get(1, 2))
    assert bridge.text is None and bridge.status == "none"
    assert (1, 2) in store.rows


def test_unknown_concept_raises_before_any_llm_call():
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(b.UnknownConcept):
        run(b.BridgeService(MemoryStore(CONCEPTS), llm(handler)).get(1, 99))


def test_prefetch_dedupes_and_fills_the_cache():
    store = MemoryStore(CONCEPTS)
    service = b.BridgeService(store, llm(lambda r: httpx.Response(200, json=reply("Prefetched."))))

    async def scenario():
        scheduled = service.prefetch([(1, 2), (1, 2), (2, 1)])
        await asyncio.gather(*service._in_flight.values())
        return scheduled

    assert run(scenario()) == 2
    assert set(store.rows) == {(1, 2), (2, 1)}


def test_endpoints_map_errors_to_status_codes():
    class Stub:
        async def get(self, src, dst):
            if dst == 99:
                raise b.UnknownConcept("nope")
            if dst == 98:
                raise b.LlmUnavailable("no key")
            return b.Bridge(src, dst, "Because.", "test/model", cached=True)

        def prefetch(self, pairs):
            return len(pairs)

    with TestClient(app) as client:
        app.state.bridges = Stub()
        ok = client.get("/bridges/1/2").json()
        assert ok == {"src_id": 1, "dst_id": 2, "status": "ready", "text": "Because.", "model": "test/model",
                      "cached": True}
        assert client.get("/bridges/1/99").status_code == 404
        assert client.get("/bridges/1/98").status_code == 503
        resp = client.post("/bridges/prefetch", json={"pairs": [{"src_id": 1, "dst_id": 2}]})
        assert resp.status_code == 202 and resp.json() == {"scheduled": 1}


class FakeVerdict:
    def __init__(self, faithful):
        self.faithful = faithful
        self.unsupported_claims = [] if faithful else ["made up"]
        self.cost_usd = Decimal("0.001")

    def notes(self):
        return {"unsupported_claims": self.unsupported_claims, "explains_link": True}


def gated(texts, verdicts):
    """A service whose LLM replies `texts` in turn and whose judge answers `verdicts` in turn."""
    texts, verdicts = iter(texts), iter(verdicts)
    store = MemoryStore(CONCEPTS)

    async def checker(src, dst, text):
        return FakeVerdict(next(verdicts))

    service = b.BridgeService(store, llm(lambda r: httpx.Response(200, json=reply(next(texts)))), checker, "judge/m")
    return service, store


def test_gate_keeps_a_bridge_that_passes():
    service, store = gated(["Traders rested there."], [True])
    assert run(service.get(1, 2)).text == "Traders rested there."
    check = store.rows[(1, 2)]["check"]
    assert check.faithful and check.model == "judge/m" and check.notes["rejected"] == []


def test_gate_rewrites_a_failing_bridge_and_sums_costs():
    service, store = gated(["Founded in 1066.", "Traders rested there."], [False, True])
    assert run(service.get(1, 2)).text == "Traders rested there."
    row = store.rows[(1, 2)]
    assert row["cost"] == Decimal("0.000152") and row["check"].cost_usd == Decimal("0.002")
    assert row["check"].notes["rejected"][0]["text"] == "Founded in 1066."


def test_gate_stores_none_when_no_attempt_passes():
    service, store = gated(["Founded in 1066.", "Built by Romans."], [False, False])
    bridge = run(service.get(1, 2))
    assert bridge.text is None and bridge.status == "none"
    assert not store.rows[(1, 2)]["check"].faithful and len(store.rows[(1, 2)]["check"].notes["rejected"]) == 2


def test_gate_does_not_judge_no_connection():
    service, store = gated(["NO_CONNECTION"], [])
    assert run(service.get(1, 2)).status == "none" and store.rows[(1, 2)]["check"] is None
