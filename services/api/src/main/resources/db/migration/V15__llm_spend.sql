-- What the ML service spent on LLM calls each day (UTC), to stop at LLM_DAILY_BUDGET_USD. Includes calls
-- whose result was thrown away, which the costs in bridges can miss.
CREATE TABLE llm_spend (
    day      DATE PRIMARY KEY,
    cost_usd NUMERIC(12, 8) NOT NULL,
    calls    INTEGER NOT NULL
);
