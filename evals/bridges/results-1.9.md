# Bridge faithfulness (task 1.9)

A bridge is **faithful** when every claim in it is stated in, or follows directly from, the two
Wikipedia summaries it was written from. A true fact from outside them counts as unfaithful: the
card cites those two summaries as its source.

## LLM judge

`services/ml/tangent_ml/judge.py`: `openai/gpt-5-mini` (low reasoning effort, JSON output), a different
model family from the generator (`google/gemini-2.5-flash-lite`). It lists unsupported claims; a bridge
is faithful when the list is empty. About $0.75 per 1K bridges.

## Results (judge)

| | Faithful |
|---|---|
| Prompt v1, all 467 stored bridges | 313 (67.0%) |
| Prompt v1 vs v2 on the same 100 pairs (`compare-v1-v2.jsonl`) | 65% → **81%** |
| After the gate: 154 v1 failures rewritten with v2, up to 2 tries each | 130 rewritten and passing, 24 hidden (shown as no bridge) |
| Live, new pairs through the service with the gate on | 23 of 25 shown, all passing; 2 needed a rewrite, 2 hidden |

What v1 got wrong, read from the judge's notes and checked against the summaries:

- **Outside knowledge**, mostly true: "Pierre Joliot is her son" (his summary never names his
  parents), "proven in 1882", Colossus "at Bletchley Park" (not in either summary).
- **Filler presented as fact**: "learning about the company ... would be interesting", "a relevant next step".
- **Small distortions**: the tantō called a sword (the summary says knife); Xiphosura called a class (an order).

v2 asks for the link only, from the passages only, in the third person, and makes NO_CONNECTION a
normal answer. The model still never declines (0 of 100), so the judge gate, not the prompt, is what
keeps unsupported bridges off cards.

## Human labels and judge agreement

`labels-1.9.csv`: 100 bridges, blind (the judge's verdicts are in `labels-1.9.key.json`): 80 drawn at
random from what is shown now, 20 from the v1 texts the gate rewrote away, so the judge's agreement
is measured on both classes. Score with:

    cd services/ml && uv run python -m tangent_ml.eval_bridges agreement ../../evals/bridges/labels-1.9.csv

**Pending:** labels.

## Cost

The whole 1.9 run (judging 467 + 100 compared + rewrites + live) cost $0.66 on the Tangent key. Steady
state per new bridge: generation $0.06 + judge $0.78 per 1K, once per pair.
