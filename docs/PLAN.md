# Tangent: Execution Plan

> Daily rabbit holes across everything (history, science, art, tech, culture) that know what you
> already know. Trails mix Wikipedia articles, videos, papers and museum objects, ordered by how
> millions of people actually navigate Wikipedia.

This is the working plan: what we build, in what order, how we know each piece is done, and what
it should produce for the resume. Architecture details live in [design.md](design.md).

---

## 1. Goals

| Goal | Measured by |
|---|---|
| A product people come back to | 100+ real users, D7 retention ≥ 25%, trail completion rate |
| Fill resume gaps for big tech | Java (Spring Boot), distributed systems (Kafka), recommendation/ranking, RAG with evals, AWS |
| Defensible ML, not a wrapper | Offline metrics (NDCG@10, entity-linking precision, bridge faithfulness) and one real A/B result |
| Cheap | $0 while building locally; ~$30/mo at launch, covered by AWS credits |

**Non-goals for v1:** iOS App Store release, user-generated content beyond trail remixes,
languages other than English, more than 5 sources.

---

## 2. Where we are (Phase 0: done)

- [x] Monorepo: `apps/mobile` (Expo), `services/api` (Spring Boot 4, Java 25), `services/ml`
      (FastAPI), `services/ingest` (connectors), `pipelines/offline` (DuckDB)
- [x] Docker Compose: Postgres 17 + pgvector + pg_trgm, Redis 7, Redpanda + console
- [x] Flyway schema V1: concepts, concept_edges, content_items, content_concepts, users,
      user_concept_knowledge, bridges, trails, trail_steps, interaction_events
- [x] Clickstream pipeline: Nov 2026 dump → 200K concepts, 3.6M edges loaded (1M/10.6M possible)
- [x] API: concept search, beam-search trail generation, event ingestion → Kafka
- [x] Wikipedia connector: REST summaries → `ContentNode` → `raw.content.wikipedia`
- [x] Expo app for iOS, Android **and web** (one codebase): seed input, swipeable trail cards,
      Back/Next + arrow keys on desktop, event tracking
- [x] Unit tests: trail finder, connector normalization, clickstream build, ML app

**Known problems seen in real trails** (these drive Phase 1):
1. ~~Drift: `Silk Road → Silk → Bombyx mori → Morus alba → Tom McClintock → …`~~ reduced by 1.6:
   Silk Road now runs Parthian Empire → Kushan Empire → Yuezhi → Bactria; off-topic steps across
   50 seeds fell from 21% to 4.3%.
2. ~~Echo chambers: `Taylor Swift → 5 of her albums`~~ fixed by 1.6: same-category steps fell from
   17% to 0.3%, using categories read from Wikipedia short descriptions.
3. ~~"List of …" and bot-inflated pages (`.xxx` in the top 5)~~ fixed by 1.4: 6,212 lists and 290
   date pages hidden; popularity now ranks by clicks between articles, so `.xxx`, `Hyphen-minus`
   and `.xyz` left the top 100. The Black hole trail lost its two "List of" steps.
4. ~~Cards have no summaries~~ fixed by 1.2: `SummaryLoader` consumes `raw.content.wikipedia`;
   replaying 36 messages left an identical row fingerprint, consumer lag 0. Backfill (1.3) then
   filled 199,727 / 200,000 concepts (99.86%), 0 failed batches, empty dead-letter topic.
5. ~~77 titles kept the clickstream dump's escaping~~ fixed by 1.4: the job unescapes titles and
   renamed the old rows in place (ids kept); 76 of 77 now have summaries.
6. ~~Drift (1) and echo chambers (2) are scoring problems~~ addressed by 1.6 (see above).
7. Climbing to general pages: `Moon → Earth → Planet → … → Physics → Science`
   (4 of the 7 trails a rater marked incoherent in 1.6),
   `Mitochondria → … → Life → Matter → Natural science`. Each step is close to the last, so drift
   doesn't fire. In-link counts don't separate these pages (Observable has 6 sources, Ottoman Empire
   583). Candidate signal for later: how much more traffic flows into a page than out of it.

---

## 3. How we work

**Branching and commits**
- `main` is always runnable. One branch per task: `feat/summary-loader`, `fix/trail-drift`.
- Small commits with clear messages; open a PR to `main` even when working alone (CI runs there,
  and the PR history becomes portfolio evidence).

**Definition of done for every task**
1. Code + tests (unit tests always; Testcontainers integration test when it touches Postgres/Kafka)
2. `make test` passes locally and in CI
3. A measurable check where relevant (a metric, a latency number, a screenshot)
4. README/design doc updated if behavior or setup changed

**Weekly rhythm (part-time, ~8–12 h/week)**
- Mon: pick the week's tasks from this file
- Mid-week: build
- Weekend: test with friends, write down metrics in `docs/metrics.md`, adjust next week

**Decision log:** record notable choices as short ADRs in `docs/adr/NNN-title.md`
(context → decision → consequences). These become interview talking points.

---

## 4. Phases

Timeline assumes part-time work around co-op. Each phase ends with something usable.

### Phase 1: Trails worth reading (3–4 weeks)

**Outcome:** 10 friends use the app daily; trails stay on topic and have real cards.

| # | Task | Details | Done when |
|---|---|---|---|
| 1.1 ✅ | Push to GitHub + CI | Private repo, GitHub Actions: Gradle tests, pytest, `tsc` | CI green on a PR |
| 1.2 ✅ | Summary loader | Kafka consumer (Java, Spring Kafka) on `raw.content.wikipedia` → upsert `concepts.summary/qid/thumbnail_url`; idempotent on `source:external_id` | Replaying the topic twice gives identical rows |
| 1.3 ✅ | Bulk summary backfill | Connector batch mode over the 200K titles with rate limiting + retries; resumable via a checkpoint | ≥ 95% of concepts have a summary. **Result:** 99.86% (199,727), 64% with an image; MediaWiki Action API at 20 titles/request (~10K requests, 5 req/s, ~70 min); stopped and resumed mid-run with no gaps |
| 1.4 ✅ | Graph hygiene | Drop `List of…`, year/date pages, bot spikes (pageviews/clickstream ratio outliers), redirects; unescape the 77 quoted titles. **Done as flags, not deletes** (`excluded_reason`, `suspected_bot_traffic`; `make hygiene`). Bot traffic is flagged, not hidden: the rule also caught Ansel Adams and Limonene, so the visit count is distrusted while the topic stays | Top-100 concepts look human-curated on inspection |
| 1.5 ✅ | Embeddings | Embed summaries with `bge-small-en-v1.5` (Colab GPU or overnight CPU) → `concepts.embedding` (halfvec) + HNSW index | `/api/concepts/{id}/similar` returns sensible neighbors. **Result:** 193,404 concepts embedded on the M2 GPU (fp16, 122/s, ~27 min; CPU was 20/s), HNSW index 216 MB built in 152 s, queries 11–20 ms through the API (9 ms in Postgres, index scan with filtered iterative search). Spot-checked 12 topics: Octopus, Jazz, Mitochondria, Ramen, Byzantine Empire are spot on; misses are lexical (Bloom filter → Filter bubble, Ansel Adams → Charles Francis Adams Sr.), which 1.6 offsets by combining with click edges |
| 1.6 ✅ | Coherence + variety scoring | Trail score adds: similarity of each step to the trail centroid (anti-drift), penalty for same-category consecutive steps (anti-echo), surprise bonus (start/end distance) | Hand-labeled set of 50 trails: ≥ 80% rated "coherent" by 2 raters. **Result:** passed. Rated coherent by rater 1 on 49/50 (98%) and rater 2 on 43/50 (86%) (`evals/trails/ratings-1.6.csv`). Four of rater 2's seven `n`s are climbs to general pages (Jazz, Hip-hop, Moon, Mitochondria: known problem 7). Over 50 fixed seeds, off-topic steps 21% → 4.3%, same-category steps 17% → 0.3% (categories = head noun of 186,651 Wikipedia short descriptions), near-repeats 9% → 6%. Anchoring the drift centroid half on the seed stopped gradual climbs (Jazz → … → Physics) that a plain mean followed. Cost: trails end a little closer to the seed (start-end similarity 0.58 → 0.64) and take ~110 ms instead of ~20 ms (feature lookups per beam step; the in-memory graph will remove them) |
| 1.7 ✅ | In-memory graph | Load top-30 edges per node into CSR arrays at startup; Postgres stays the source of truth | p95 trail generation < 50 ms (k6). **Result:** p95 18.8 ms at 20 trails/s (k6, 60 s, random seeds from the 50 eval topics), 7.9 ms at 100/s; the Postgres path measured 204 ms on the same test. Snapshot: 193,404 concepts, 3,381,246 edges and half-precision embeddings, ~184 MB, loaded in the background in 19 s (the API is up in 4 s and serves from Postgres meanwhile). All 50 eval trails are identical on both paths (edge ties now break by id in both). Not yet: reloading on a schedule; restart the API to pick up new data |
| 1.8 ✅ | Bridge text | ML service generates "why this connects" per edge via OpenRouter; cached in `bridges`; API attaches to trail steps | Bridges shown on cards; cost per 1K bridges recorded. **Result:** 465 bridges for 80 trails with `google/gemini-2.5-flash-lite`, 0 failures: **$0.050 per 1K bridges** (avg 349 prompt + 37 completion tokens, cost from OpenRouter usage accounting), LLM latency p50 375 ms / p95 522 ms. Trails never wait: cached bridges come with the trail, the rest are prefetched in the background (trail p95 still 17 ms) and cards fetch pending ones. Cached per pair, so cost grows with distinct edges used, not users. For 1.9: the model never answered NO_CONNECTION (0/465), and some bridges pad with an unrelated second fact or address the reader |
| 1.9 🟡 | Bridge faithfulness eval | 100 bridges labeled faithful/unfaithful; LLM-judge agreement measured; regenerate failures | ≥ 90% faithful. **Built:** LLM judge (`gpt-5-mini`, other model family) on every bridge; prompt v2 (65% → 81% judge-faithful on the same 100 pairs); the service now stores a new bridge only if it passes (up to 2 writes, else none), so all 466 shown bridges pass the judge. **Human labels (100):** shown bridges 87.5% faithful (70/80), short of 90%; judge agreement 76%, kappa 0.19: it misses link claims neither summary states and dropped hedges, and over-flags filler. **Next:** judge v2 for those patterns, tuned on half the labels and tested on the other half ([results](../evals/bridges/results-1.9.md)) |
| 1.10 🟡 | App polish | Card design, "from X" breadcrumb, progress, Go deeper, Know it, saves list, error/empty states | 10 friends complete ≥ 3 trails each. **Built:** search-as-you-type with example topics; breadcrumb of the path (tap to go back), progress bar, end-of-trail page (keep going from the last topic, share/copy link); Know it (marks known, next card), Go deeper (in-app browser), Save + saves screen, all kept on the device; clear errors with retry; events carry a device id and trail id, `make trail-stats` counts completions. **Pending:** the friends test needs the app reachable outside this Wi-Fi (hosting is phase 5, or a temporary tunnel) |
| 1.11 🟡 | Expo Router + web | Move screens to Expo Router (`src/app/`), URL per trail (`/trail/[id]`), responsive layout, keyboard nav (done: max-width column, Back/Next, arrow keys) | Same trail works on phone and at a browser URL. **Built:** screens in `src/app/` (home, `/trail/[id]`); every generated trail saved (`trails`/`trail_steps`, one statement, async commit) and served by `GET /api/trails/{id}`; a direct load of a trail URL works on web; tall cards scroll with Back/Next pinned; iOS and Android bundles build. Trail p95 24–29 ms with saving. **Pending:** open the same trail on a phone in Expo Go |

**Resume evidence:** p95 trail latency, coherence rate, bridge faithfulness %, cost per 1K bridges.

### Phase 2: Mixed media + entity linking (3 weeks)

**Outcome:** trails include videos, papers and museum objects attached to the right concepts.

| # | Task | Details | Done when |
|---|---|---|---|
| 2.1 ✅ | Connector framework | Base class: fetch → normalize to `ContentNode` → produce; retries, rate limits, checkpoints, metrics | New connector = one file + tests **Done:** `tangent_ingest/connector.py` + `python -m tangent_ingest <source>`; Wikipedia moved onto it (old checkpoints still resume); a source is found by its file name, so a new one is `sources/<name>.py` + a test |
| 2.2 ✅ | OpenAlex connector | Top-cited works per concept area; abstract (where licensed), year, authors, citations | 20K+ papers ingested **Done:** 24,999 papers, 250 of 252 subfields, in 254 requests (~$0.03, no key); 1,588 with openly licensed abstracts; stored in `content_items` by the API's ContentLoader (V8 adds `description`) |
| 2.3 ✅ | Museum connectors | Smithsonian Open Access (CC0 only) + Met API (`isPublicDomain`) | 20K+ objects with images **Done:** 20,539 CC0 objects, all with an image URL and a one-line description: 16,401 from 12 Smithsonian museums (7,302 with curators' text) and 4,138 from the Met, whose firewall allows about 1 request/s |
| 2.4 🟡 | YouTube connector | List uploads of hand-picked channels (search is capped at 100 calls/day); embed-only; metadata only, refreshed within 30 days | Videos for top 2K concepts **So far:** 112,281 videos from 188 channels for ~7,500 units, $0; a video title names 1,237 of the top 2,000 concepts (62%), 920 of them in three or more videos (`make video-coverage`). **Left:** once the linker (2.5) shows the real gaps, fill them with the 100 daily searches |
| 2.5 ✅ | Entity linker | Candidates from exact title/alias matches (Wikidata aliases, held in memory: faster than pg_trgm per phrase) + source ids + nearest embeddings → embedding rerank → LLM fallback for ambiguous cases (built, off until approved); consumer `raw.content.*` → `content.linked` → `content_concepts` | Running continuously off Kafka **Done:** `make linker`, ~60 items/s on an M2; all 158K items linked through Kafka, 0 dead letters. 50% of items get a link (YouTube 56%, papers 52%, Met 42%, Smithsonian 33%); 31,757 concepts have content, 1,298 of the top 2,000. A hand check of 60 random links found ~55 right (rough precision 0.92; 2.6 measures it). 370K Wikidata aliases for 144K concepts (`make aliases`) |
| 2.6 🟡 | Linker eval set | 300 hand-labeled items across sources in `evals/entity_linking/` | Precision ≥ 0.85, recall ≥ 0.70 reported in README **Done:** 300 items labelled (`make linker-evalset`, `make linker-eval`). Rules only: precision 0.94, recall 0.39. Rules + LLM near-miss step: 0.83 / 0.73 (the same on the held-out half), ~$3 to run on all 158K items, off until approved. Neither setting meets both targets; recall is an upper bound (only offered or added topics count) |
| 2.7 🟡 | Mixed-media trails | Trail assembly picks the best attached item per step; constraint ≥ 2 media types per trail | Example trails in README with screenshots **Done:** `MediaPicker` takes the most confident links (≥ 0.6) with ≥ 2 kinds when possible; the search rewards steps that add a kind. Half of all steps show an item; 34 of 50 eval trails mix 2+ kinds. Not all can: some regions only have videos, and a bigger bonus drifted trails off-topic. Screenshots and examples in README |
| 2.8 ✅ | Wikidata edges | Typed relations (influenced by, part of, located in) as a second edge source | Coverage for concepts with sparse clickstream **Done:** `make relations`: 705K facts, 121K edges for concepts with fewer than 10 click edges. Concepts with under 5 next steps: 11,933 → 7,760; with none: 440 → 186. Of 300 sparse seeds, 16 → 7 have no trail. Evaluation trails unchanged in quality; trails from sparse concepts still wander off-topic about as often as before |

**Resume evidence:** items ingested, linker precision/recall, Kafka throughput (events/s).

### Phase 3: Personalization (3 weeks)

**Outcome:** each user's trails target their frontier; we can measure whether ranking helps.

| # | Task | Details | Done when |
|---|---|---|---|
| 3.1 ✅ | Auth | Supabase Auth (Google/Apple sign-in), JWT verified in Spring Security; `users` rows | Sign-in works in the app **Done:** Google sign-in on the web and in Expo Go on an iPhone, tried with a real account: user row created, events filed under it. Optional; reading works signed out. No Apple sign-in (needs a paid developer account) |
| 3.2 ✅ | Onboarding | Pick interests + swipe know/don't on ~15 concepts → initial knowledge | < 2 min flow, completion tracked **Done:** `/welcome`: 17 interests, 15 topics from 255 hand-picked ones; works signed out and moves to the account at sign-in. `make trail-stats` reports completion and time. Not yet timed with real people |
| 3.3 ✅ | Event pipeline | Kafka consumers: durable sink to `interaction_events` (idempotent on `event_id`), knowledge updater, trending counters | Replaying events is safe; lag dashboard **Done:** three consumer groups; replaying all 195 real events left identical fingerprints for events, knowledge and trends. Lag in Redpanda Console and `make lag`. The updater handles "Know it" only; the rest is 3.4 |
| 3.4 ✅ | Knowledge model | `p_known` updates from know_it/complete/skip; propagation to graph neighbors; frontier query | Unit tests + offline replay looks sensible **Done:** replayed all 195 real events twice with identical results; `make knowledge` prints them. After the Botticelli cards, a Leonardo da Vinci trail goes on to Caravaggio instead of back to Botticelli. Weights are judgement calls until there is data to fit them to |
| 3.5 ✅ | Candidate pool | Nightly precompute of popular trails + per-request personalized trails | Feed served from Redis in < 30 ms **Done:** 255 trails made nightly in 4–15 s, from the hand-picked onboarding topics (Wikipedia's most-read pages are mostly films, politicians and adult sites). Signed out: p95 10 ms at 100 requests/s. Signed in: p95 under 6 ms inside the API, about 20–110 ms when it has to be made again. Shown on the start screen |
| 3.6 🟡 | Learned ranker | LightGBM LambdaMART on trail features (coherence, surprise, novelty, interest match, media mix, popularity); labels = completion/save | Offline NDCG@10 beats heuristic **Built, waiting for data:** lists, features and opens are recorded; training, comparison and serving work on simulated readers. No real NDCG yet: 0 usable lists on 2026-12-22, and it needs 200 from 20 readers. Run `make ranker` as people use the app |
| 3.7 🟡 | A/B framework | Deterministic bucketing by hash(user_id, experiment); exposure logging; per-variant metrics | First A/B readout: heuristic vs ranker **Built, waiting for readers:** split and interleaved tests, groups by hash, exposure from what the app reports as seen, a fixed number of readers with no result before it. Rehearsed on made-up readers through the real API, Kafka and ML service: it trained a ranker, tested it and switched it on. No real readout yet: it needs a ranker that passes 3.6 and at least 50 readers to notice even a large difference |
| 3.8 | Analytics | PostHog for funnels and retention cohorts | D1/D7 visible |
| 3.9 ✅ | Vector candidates | HNSW search around what a person knows adds topics no link leads to; 2 of their 5 frontier trails are kept for them | Candidates per concept measured; visible on the start screen **Done:** median possible next topics 7 → 34 over 500 random concepts; recall@30 97%, 10 ms against 178 ms exact. `by_meaning` is recorded for the ranker. Whether readers like them needs readers |
| 3.10 ✅ | Next-click ranker | LightGBM LambdaMART trained on Wikipedia's clickstream orders the topics found by meaning | Beats every simple rule on a later month and unseen topics **Done:** NDCG@10 0.790 on 4,349 topics, against 0.749 for the best rule and 0.611 for similarity alone. General taste, not personal; 3.6 still waits for readers |
| 3.11 ✅ | Retrieval for bridges | When two summaries don't support a bridge, passages from the two full articles are retrieved (vectors + BM25) for the second try | Retrieval measured; more pairs get a bridge that passes **Done:** linking passage in the top 3 for 86% of 296 cases; 21 of 28 failed pairs pass with passages, 4 with summaries again. Judged by an LLM that agreed with a person on 76% |
| 3.12 ✅ | Search by other names | The search box also matches Wikidata's other names ("WW2", "heart attack"), and the app shows which one | Other names work; typing a title is as good as before **Done:** 13 of 15 tried names come first (3 before); for 150 popular titles, the right one is suggested as often as before after 3, 5 and 8 letters |
| 3.13 ✅ | Keep adult topics out | A rule in the database (`is_adult`) marks sexual and pornographic topics; trails, suggestions and search skip them, and trails already made with one no longer open | None in the day's ready-made trails; health, identity, art and biology topics stay **Done:** 990 of 200K topics blocked; none in 255 ready-made trails, read by hand; 47 look-alikes (Hokusai, syphilis, same-sex marriage) stay. A word rule plus hand-picked titles, so a rare one can slip through |

**Resume evidence:** NDCG lift, A/B result on completion rate, retention numbers.

### Phase 4: Prep mode, trending, social, web (2–3 weeks)

| # | Task | Done when |
|---|---|---|
| 4.1 | Prep mode: free text ("Lisbon trip next week") → entity linking → seed concepts → constrained trail | 20 prep prompts produce on-topic trails |
| 4.2 | Trending: Wikimedia EventStreams + hourly Pageviews → spike detection in Redis → trending trails | Trend-to-trail latency measured |
| 4.3 | Daily trail + push notifications (Expo push), per timezone, deduped | Delivered to test devices |
| 4.4 | Share + remix: share link with preview image (Expo Router static rendering), follow friends, branch from a friend's trail | Shared link opens the trail in a browser |
| 4.5 | Web deploy: `expo export --platform web` → Vercel; landing route; hidden admin route for eval + A/B dashboard | Public URL anyone can open |
| 4.6 | Knowledge map (fog of war) + monthly recap | Visible in app |

### Phase 5: Hardening and launch (2 weeks)

Started before phase 4 (2026-12-22). This is a personal project that probably won't have many users, so the aim is a
safe, cheap deployment, not a launch. The order: 5.5 safety, people's data, one-command server setup, then 5.2 and 5.3.

| # | Task | Done when |
|---|---|---|
| 5.1 🟡 | AWS account on the **Free plan** (created 2026-12-22; ends after 6 months or when the credits are used), MFA, zero-spend alert. Never upgrade it to a paid plan | Alerts confirmed |
| 5.2 🟡 | Terraform (`infra/aws`): one EC2 `c7i-flex.large` (allowed on the Free plan), fixed address, S3, ECR, roles, credit alerts; no ALB/NAT/RDS/EKS/MSK. About $2 of credits a day when on, $6 a month when off, so it switches itself off at night. Practised on every PR against a simulated AWS; not yet on the real one | `make aws-apply` from scratch works |
| 5.3 🟡 | Deploy: after a merge GitHub builds the images (ECR, so the server needs no stored key), and the server installs them or goes back to the last good release; Caddy for TLS; backups to S3, and to the laptop with `make aws-backup-download`. Practised on every PR against a simulated AWS; not yet on the real one | Push to main → deployed |
| 5.4 | Observability: OpenTelemetry → Grafana Cloud, Sentry for app + API | Traces across API → ML → Postgres |
| 5.5 🟡 | Load test with k6; security pass (rate limits, input validation, secrets, CORS) | Numbers in README **Done before going online:** request limits, daily LLM budget, private ports and status pages. Also account deletion, a privacy page and a daily YouTube refresh. `make server` runs the whole site with HTTPS, its own database password, one open service and daily backups. Left: off-server copies of the backups (5.3) |
| 5.6 | Launch: Waterloo Discords/clubs, r/wikipedia-style communities | 100+ users |
| 5.7 | Write-up: README with architecture diagram, metrics, demo video, ADRs | Ready to link on the resume |

---

## 5. Accounts and setup by phase

| When | Account / setup | Why | Cost |
|---|---|---|---|
| **Now** | GitHub repo (you're already signed in to `gh`) | Backup + CI; the project folder is deleted with this Claude session | Free |
| **Now** | Wikimedia User-Agent contact (no account) | Wikimedia blocks generic clients; put a contact (e.g. your GitHub URL) in `.env` | Free |
| **Now** | Expo Go on your phone (no account needed to start) | Run the app on a real device | Free |
| Phase 1 (bridges) | OpenRouter: a **new key just for Tangent** with a $5 limit | Bridge text generation | ~$5–10 total |
| Phase 1 (embeddings) | Google account for Colab (you have one) | Free GPU for embeddings | Free |
| Phase 2 | Google Cloud project + YouTube Data API key | Video cards | Free (quota) |
| Phase 2 | api.data.gov key (Smithsonian) | Museum objects | Free |
| Phase 2 | OpenAlex: check whether a free key is now required | Papers | Free |
| Phase 3 | Supabase project | Auth | Free tier |
| Phase 3 | PostHog | Product analytics | Free tier |
| Phase 4 | Expo account (EAS) | Push notifications, builds | Free tier |
| Phase 4 | Vercel | Hosts the Expo web build | Free |
| Phase 5 | **AWS** (not before: credits clock starts at sign-up) | Hosting | $0 on credits |
| Phase 5 | Grafana Cloud, Sentry | Observability | Free tiers |
| Optional | AWS Student Rewards, GitHub Student Developer Pack | Extra credits | Free |
| Optional | Apple Developer ($99/yr), Google Play ($25 once) | Store releases | Paid, skip for v1 |

**Secrets rule:** every key goes in `.env` (git-ignored) locally and GitHub Actions secrets in CI.
Never commit keys; never reuse keys from other projects.

---

## 6. Metrics to collect (fill in as you go)

| Area | Metric | Target |
|---|---|---|
| Product | D1 / D7 retention | 40% / 25% |
| Product | Trail completion rate | ≥ 50% |
| Product | Shares per 100 trails | track |
| Trails | Coherence rate (human-rated) | ≥ 80% |
| Trails | p95 generation latency | < 50 ms |
| Bridges | Faithfulness | ≥ 90% |
| Linking | Precision / recall | ≥ 0.85 / 0.70 |
| Ranking | Offline NDCG@10 lift vs heuristic | > 0 |
| Ranking | A/B lift on completion | measured |
| Systems | Events/s through Kafka, consumer lag | track |
| Cost | $/month, $ per 1K bridges | < $30, track |

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| Scope creep (many sources) | Phase 1 is Wikipedia only; each source is a plugin added later |
| 8 GB laptop | 200K concepts locally, Docker capped at 4 GB, stop stack when idle (`make down`) |
| Disk space (~45 GB free) | Keep `pipelines/offline/data` pruned; DuckDB temp capped at 10 GB |
| Bridge hallucination | Grounded prompt, NO_CONNECTION escape, faithfulness eval, user reports |
| YouTube quota | List channel uploads instead of searching; own cap of 8K units/day; a daily job refreshes videos after 20 days, and any past 30 aren't shown (30-day storage limit) |
| Licensing | Show CC0 / CC BY(-SA) with attribution; embed or link everything else |
| Cold start | Onboarding swipes + popularity priors + trending trails |
| Losing the code | Push to GitHub before anything else |

---

## 8. Resume bullets this should produce

- Built a mixed-media recommendation engine linking **N** concepts across Wikipedia, OpenAlex,
  YouTube and museum archives via entity resolution (**P** precision), served by Java Spring Boot
  with beam search over a **E**-edge clickstream graph at **L** ms p95.
- Streamed user events through Kafka (Redpanda) into a real-time knowledge model and LightGBM
  ranker; A/B test improved trail completion by **X%**.
- Grounded LLM bridge generation with a faithfulness eval (**F%**), cached per edge to keep cost
  under **$C** per 1K trails; deployed on AWS (EC2, S3, Terraform, CI/CD) for **U** users with
  **R%** D7 retention.
