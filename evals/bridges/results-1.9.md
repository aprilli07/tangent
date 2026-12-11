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

### Results (100 labels, one rater, `labels-1.9-human.csv`)

| | Human says faithful | Judge says faithful |
|---|---|---|
| 80 shown bridges (random) | **70 (87.5%)**, target ≥ 90% | 80 (all passed the gate) |
| 20 v1 texts the gate rewrote away | 14 | 0 |

Judge vs human on all 100: **76% agreement, Cohen's kappa 0.19** (weak). It caught 6 of the 16
bridges the rater failed, and failed 14 the rater passed.

**Not met yet.** 87.5% of 80 has a 95% interval of roughly 78–94%, so it is not clearly below 90%
either, but the judge is not good enough to be the gate on its own. Its errors fall into patterns:

- **Missed: the link itself is asserted, not stated.** Each fact is in a summary, but neither says
  they connect: the nautilus belonging to Mollusca, MSV Duisburg playing in that 3. Liga season,
  laverbread in a full breakfast, these sagas being the sources for Leif's voyages.
- **Missed: a hedge dropped.** Legend presented as fact (Ertuğrul serving Rum), "intended to protect"
  as protecting (Terracotta Army), "may have prompted" as the cause (Judith Quiney).
- **Over-flagged: filler.** "Learning about X would be interesting / a logical next step" sentences
  claim nothing checkable. The rater's instructions said to pass them; the judge's prompt fails them.
  These are all v1 texts; v2 no longer writes them.
- **Over-flagged: one-step inference.** Cephalopods in Mollusca, gelatin's texture in marshmallows.

## Cost

The whole 1.9 run (judging 467 + 100 compared + rewrites + live) cost $0.66 on the Tangent key. Steady
state per new bridge: generation $0.06 + judge $0.78 per 1K, once per pair.
