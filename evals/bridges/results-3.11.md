# Passages from full articles (task 3.11)

When a bridge can't be written from two summaries, does retrieving passages from the two full articles help?

## Is the right passage found?

188 pairs from real trails, both directions. The right passages are the ones where Wikipedia's editors linked to the
other topic; the search never sees the links. 296 directions had such a passage and at least 10 to choose from.

| Search | First | In the top 3 | In the top 3, link not in the opening (95) |
|---|---|---|---|
| Article order | 48% | 68% | 0% |
| Meaning (bge-small) | 54% | 82% | 72% |
| Name (BM25) | 59% | 80% | 84% |
| **Both, rank fusion** | **62%** | **86%** | **85%** |

Both together beat each alone on all cases (95% intervals: +0 to +8 points over meaning, +2 to +11 over name). Where
the link is not in the opening, name alone does as well. A passage without a link can still be a good one, so these
numbers are somewhat low.

## Are the bridges better?

One new bridge per pair each way, same writer (`gemini-2.5-flash-lite`) and rules. "Passes" means the judge
(`gpt-5-mini`) found every claim in the text the writer was given, and that it explains the link. Every bridge is in
`compare-v2-v3.jsonl`. The run cost $0.22.

| Pairs | Summaries | Passages | Better / worse | McNemar p |
|---|---|---|---|---|
| Had no bridge: the summaries failed before (28) | 4 | **21** | 18 / 1 | < 0.001 |
| Had a bridge (100, random) | 88 | 85 | 6 / 9 | 0.61 |

So the summaries stay the first try, and passages are used for the second. The 28 test exactly that situation.

## Limits

- The judge is weak: it agreed with a person on 76% of bridges (`results-1.9.md`). Nobody has labelled these ones.
- Reading all 28, most rescued bridges state a real link ("Sailors named penguins after the great auk"). A few pass
  without really doing so: mercury-arc valves and the war of the currents are never tied together.
- With passages the writer called a topic "Concept A" or "Concept B" more often (7 of 128, against 2). Such a text now
  counts as failed.
- 28 pairs is a small set, and it was the trails opened during development that chose them.
- This tests vectors and names together. The server searches by name only.
