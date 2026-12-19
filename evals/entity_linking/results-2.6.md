# Entity linker eval (2.6-v3)

300 hand-labelled items (`labels-2.6.csv`); linker re-run on them. Recall counts only right topics among the options or added by the labeller, so it's an upper bound.

## Rules only

| Source | Items | With a link | Links | Precision | Recall |
|---|---|---|---|---|---|
| met | 50 | 17 | 21 | 0.90 | 0.40 |
| openalex | 80 | 44 | 61 | 0.93 | 0.45 |
| smithsonian | 50 | 12 | 14 | 0.93 | 0.33 |
| youtube | 120 | 68 | 86 | 0.95 | 0.38 |
| **all** | 300 | 141 | 182 | 0.94 | 0.39 |

Held-out half (150 items the thresholds weren't set on): precision 0.93, recall 0.38.
1 links weren't among the labelled options: not counted.

## Rules + LLM (google/gemini-2.5-flash-lite)

| Source | Items | With a link | Links | Precision | Recall |
|---|---|---|---|---|---|
| met | 50 | 32 | 44 | 0.77 | 0.71 |
| openalex | 80 | 69 | 124 | 0.85 | 0.82 |
| smithsonian | 50 | 23 | 32 | 0.84 | 0.69 |
| youtube | 120 | 99 | 177 | 0.84 | 0.68 |
| **all** | 300 | 223 | 377 | 0.83 | 0.73 |

Held-out half (150 items the thresholds weren't set on): precision 0.83, recall 0.73.
23 links weren't among the labelled options: not counted.

LLM: 225 calls, 0 failed, $0.0058.
