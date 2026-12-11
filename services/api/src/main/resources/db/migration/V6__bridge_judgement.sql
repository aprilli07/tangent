-- LLM-judge verdicts for bridges (services/ml/tangent_ml/judge.py). faithfulness (from V1) is 1
-- when every claim in the bridge is supported by the two source summaries, 0 otherwise; the judge's
-- reasons are kept so a failure can be read and, after regeneration, compared.
ALTER TABLE bridges
    ADD COLUMN judge_model     TEXT,
    ADD COLUMN judge_notes     JSONB,
    ADD COLUMN judge_cost_usd  NUMERIC(12, 8),
    ADD COLUMN judged_at       TIMESTAMPTZ;
