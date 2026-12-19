# Entity linker eval (plan 2.6)

300 stored items (120 videos, 80 papers, 50 Met, 50 Smithsonian), each shown with five candidate
topics: the linker's picks mixed with its nearest misses, shuffled and unmarked. A person marks which
are right, and may add an obvious missing topic.

- `make linker-evalset` sampled the items → `items-2.6.jsonl` and `labels-2.6.xlsx` (the sheet to fill in;
  `labels-2.6-to-fill.csv` is the same sheet as CSV, and whichever was saved last is read).
- `make linker-eval` turns the filled sheet into `labels-2.6.csv`, re-runs the current linker on the
  items and writes `results-2.6.md`. Run it again after changing the linker.

Precision = the linker's links marked right / its links. Recall = right topics it linked / right topics
marked or added; topics nobody offered or added aren't counted, so recall is an upper bound.

`make linker-eval` scores the rules alone; with `--llm` (run from services/ml, see the module) it
also scores the LLM step, stopping before `--max-usd` (default $0.05) is spent. Results: `results-2.6.md`.

Only ids and Wikipedia titles are committed. The sheet holds item titles and descriptions and stays
out of git: YouTube's terms don't allow keeping its data long-term.
