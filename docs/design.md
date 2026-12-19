# Tangent design notes

## Product

- **Trail of the Day**: 5–8 mixed-media cards aimed at the user's *frontier* (unknown concepts next to known ones).
- **Prep mode**: "Lisbon trip next week" → a trail covering the background you're missing.
- **Trending trails** from Wikimedia EventStreams + Pageviews spikes.
- **Knowledge map** (fog of war), monthly recap, share and remix trails.

Cards show a short summary, a visual, a "why this connects" bridge and the source. Never whole articles.

## Clients

One Expo codebase (React Native + React Native for Web) ships to iOS, Android and the browser.
Expo Router gives every screen a URL, so shared trail links open on the web for people without the
app, and recruiters can try it from a link. Phone-only features (push, haptics) use platform checks
or `.web.tsx` files. The internal eval/A-B dashboard is a hidden admin route in the same app.

## Sources (v1)

| Source | Role | Display |
|---|---|---|
| Wikipedia REST + dumps | Concept cards | Summary + thumbnail, CC BY-SA |
| Wikipedia Clickstream | Edge weights (real navigation) | Not shown |
| Pageviews API, EventStreams | Popularity, trending | Badges |
| Wikidata | Shared spine (QIDs), typed edges | Facts, CC0 |
| YouTube Data API | Video cards | Embed only; 10k units/day quota, so list channels instead of searching; refresh within 30 days |
| OpenAlex | Paper cards | Metadata CC0, link out |
| Smithsonian Open Access, Met API | Object/art cards | CC0 items only |

Phase 2: Wikivoyage, Podcast Index, Project Gutenberg, NASA, Hacker News, user-saved URLs.

## Architecture

1. **Offline (DuckDB)**: clickstream → top-N concepts + top-30 edges/node → Postgres. Embeddings
   (bge-small, 384-d halfvec) on Colab. Nightly: trail pool, bridges for hot edges, ranker retrain.
2. **Ingestion**: one connector per source → `raw.content.<source>` (Redpanda) → entity linker
   (alias match → embedding rerank → LLM fallback, see README) → `content.linked` → `content_items` + `content_concepts`.
3. **Online**: Spring Boot assembles trails (beam search over the concept graph, later an
   in-memory CSR adjacency), calls FastAPI for rerank/bridges, serves the app. Events →
   `user.events` → knowledge-model updater, trending counters, `interaction_events` sink.

### Trail score

`sum(log normalized edge weight)` (coherence, done) − `λ · p_known` (novelty, done)
+ surprise (start/end embedding distance) + interest match + quality + media diversity (ML rerank, phase 3).

### Knowledge model

`p_known` per (user, concept), updated by know-it / complete / skip, propagated to neighbors.
Frontier = low `p_known`, high-`p_known` neighbors.

## Phases

| Phase | Scope | Exit criterion |
|---|---|---|
| 0 | Repo, compose, clickstream graph | ✅ scaffolded |
| 1 | Summary loader (raw.content.wikipedia → concepts), bridges cached per edge, Expo trail UI | 10 friends using it |
| 2 | YouTube/OpenAlex/museum connectors, entity linker + 300-item eval | linker precision ≥ 0.85 |
| 3 | Onboarding, knowledge model, frontier, LightGBM ranker, A/B bucketing | first A/B readout |
| 4 | Prep mode, trending, share/remix, push, web deploy (Expo web on Vercel) | shareable trails |
| 5 | Terraform on AWS (one EC2, ~$30/mo on credits), OTel, k6, launch | 100+ users, D7 tracked |

## Cost guardrails

Build locally ($0). Create the AWS account only at launch (credits clock starts at sign-up).
Budget alerts on day one. No ALB, NAT gateway, RDS, EKS or MSK. Hosted dataset: top 200k concepts.
