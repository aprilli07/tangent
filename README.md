# Tangent

Daily rabbit holes across everything (history, science, art, tech) that know what you already
know. Trails mix Wikipedia articles, videos, papers and museum objects, linked through Wikidata
and ordered using real Wikipedia clickstream navigation.

See [docs/PLAN.md](docs/PLAN.md) for the execution plan (phases, tasks, accounts, metrics) and
[docs/design.md](docs/design.md) for architecture and data sources.

## Repo layout

| Path | What |
|---|---|
| `apps/mobile` | One Expo (React Native, TypeScript) app for **iOS, Android and web**: trail cards, events |
| `services/api` | Java 25 + Spring Boot 4: trails (beam search), concept search, event ingestion to Kafka, Flyway schema |
| `services/ml` | Python FastAPI: embeddings, bridge text via OpenRouter, (later) ranker + knowledge model |
| `services/ingest` | Source connectors producing `ContentNode` messages to Kafka: one file per source on a shared framework (retries, rate limits, checkpoints, metrics; see [its README](services/ingest/README.md)). Wikipedia, OpenAlex, the Met, the Smithsonian and YouTube done |
| `pipelines/offline` | DuckDB batch jobs: clickstream → concept graph (done), embeddings, trail pool, ranker training |
| `infra` | Postgres init; the server setup (`server`) and AWS (`aws`: Terraform, deploying) |
| `evals` | Labeled sets for entity linking and bridge faithfulness |

## Prerequisites

- Docker Desktop (or OrbStack) for Postgres + pgvector, Redis, Redpanda
- Java 25, Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node 22+
- Expo Go on your phone

## Quick start (everything local, $0)

```bash
cp .env.example .env              # set WIKIMEDIA_USER_AGENT contact; OPENROUTER_API_KEY when you need bridges
make up                           # Postgres :5432, Redis :6379, Redpanda :19092, console http://localhost:8088, daily YouTube refresh
make topics
make clickstream                  # ~450 MB download, builds concepts.parquet + edges.parquet
cd pipelines/offline && uv run python build_clickstream_graph.py --input data/clickstream-enwiki-*.tsv.gz --top-concepts 200000 --load
make hygiene                      # after loading + backfill: hide lists/dates/summary-less/adult pages, flag bot traffic, read categories (re-run any time)
make embed                        # summary embeddings for /api/concepts/{id}/similar (installs PyTorch on first run)
make api                          # http://localhost:8080 (Flyway creates the schema on first start)
make web                          # app in your browser at http://localhost:8081
make mobile                       # or scan the QR code with Expo Go on your phone
```

Try it:

```bash
curl -s localhost:8080/api/concepts/search?q=silk | jq
curl -s -X POST localhost:8080/api/trails/generate -H 'Content-Type: application/json' \
  -d '{"seedTitle":"Silk Road","length":6}' | jq '.steps[].title, .breakdown'
make eval-trails   # 50 fixed seeds: how often trails drift off topic or repeat themselves
make loadtest      # k6: 20 trails/s for 60 s; p95 must stay under 50 ms
make loadtest-feed # k6: 100 start screens/s for 30 s; p95 must stay under 30 ms
```

Each card after the first explains why it follows from the one before ("bridge" text). The ML
service writes it with an LLM via OpenRouter from the two Wikipedia summaries, once per pair, and
caches it in `bridges` with its token counts and cost. Trails never wait for it: the API returns
cached bridges and asks the ML service to generate the rest in the background, and a card whose
bridge is still `pending` fetches it from `GET /api/bridges?src=&dst=`. Without `OPENROUTER_API_KEY`
(or with the ML service down) cards just show no bridge.

```bash
make ml                                        # ML service on :8000 (reads OPENROUTER_API_KEY from .env)
curl -s localhost:8000/bridges/stats | jq      # bridges written, cost per 1K, LLM latency
```

Before a new bridge is stored, a second model (`openai/gpt-5-mini`) checks every claim in it against
the text it was written from. A bridge that fails is rewritten once; if that fails too the pair gets no bridge.
`JUDGE_BRIDGES=false` turns this off. The faithfulness eval (task 1.9) lives in
[evals/bridges](evals/bridges/results-1.9.md):

```bash
cd services/ml
uv run python -m tangent_ml.eval_bridges judge          # judge bridges not judged yet
uv run python -m tangent_ml.eval_bridges compare 100    # current prompt vs v1 on 100 pairs
uv run python -m tangent_ml.eval_bridges regenerate     # rewrite judge failures, hide what still fails
uv run --extra models python -m tangent_ml.eval_passages   # summaries vs article passages: cost estimate; --spend 0.30 runs it
```

**Retrieval from full articles.** Two summaries often don't say how their topics connect, so the rewrite gets more to
work with (`services/ml/tangent_ml/rag`): both full Wikipedia articles, split into passages, and from each the three
passages most about the other topic. They are found by embedding similarity (bge-small) and by name (BM25), combined
with reciprocal rank fusion. An article is fetched the first time it is needed and kept in Postgres.

| | Result |
|---|---|
| A passage linking to the other topic is in the top 3 (296 cases) | meaning 82%, name 80%, **both 86%** |
| Pairs the summaries had failed (28): a new try passes the judge | summaries 4, **passages 21** |
| Pairs that already had a bridge (100): a new try passes | summaries 88, passages 85: no real difference |

That is why passages are only the second try. [Details and limits](evals/bridges/results-3.11.md). The server's image
has no PyTorch, so there passages are found by name alone. `BRIDGE_PASSAGES=false` turns this off.

Trails are served from an in-memory snapshot of the graph (top 30 links per concept in CSR arrays)
and the scorer's embeddings and categories, loaded in the background ~20 s after startup (~190 MB).
Until it's ready, and with `tangent.trails.in-memory: false`, the same trails come from Postgres.
`/actuator/health` says only whether the API is up; the log has the snapshot's size. p95 at 20 trails/s: 19 ms from memory,
204 ms from Postgres.

Trails are scored on clicks people actually make between articles, plus three terms from the
summary embeddings and Wikipedia's short descriptions: a cost for steps that drift from the
trail's subject, a cost for repeating the same kind of thing (album → album → album), and a bonus
for ending somewhere surprising. Weights live under `tangent.trails.scoring` in `application.yml`.

Summaries reach cards through Kafka: the Wikipedia connector publishes to `raw.content.wikipedia`,
and the API's `SummaryLoader` upserts summary, thumbnail and Wikidata ID onto the matching concept
(idempotent; bad messages go to `raw.content.wikipedia-dlt` after retries). Concepts that haven't
been fetched yet show "Summary not fetched yet" until the bulk backfill (PLAN task 1.3) runs:

```bash
make ingest-wiki   # or: cd services/ingest && uv run python -m tangent_ingest wikipedia --titles "Silk Road" …
make backfill      # all concepts, 20 per request, ~50 min for 200K; Ctrl-C and re-run to resume
make backfill-descriptions   # short descriptions for concepts fetched before they were stored, then `make hygiene`
```

On a phone, `localhost` means the phone, so start Expo with `make phone` (macOS) and scan its QR code
in Expo Go, on the same Wi-Fi. It uses the laptop's network name (`<name>.local`) rather than its IP
address, because Supabase won't send a sign-in back to an IP address.

Screens live in `apps/mobile/src/app/` (Expo Router): `/` starts a trail and `/trail/<id>` shows
one. Every generated trail is saved, so its URL reopens it: `http://localhost:8081/trail/<id>` on
the web, `exp://<name>.local:8081/--/trail/<id>` in Expo Go, and `tangent://trail/<id>` in a build of
the app. The API side is `GET /api/trails/<id>`.

The start screen suggests topics as you type (`GET /api/concepts/search`: exact title or its
singular first, then case-insensitive prefixes ranked by Wikipedia link clicks, then fuzzy matches
for typos). Saved cards stay on the device, signed in or not. Every event carries the trail id and an
anonymous device id.

```bash
make trail-stats   # trails completed per device; onboarding completion and time
```

### User events

What people do in the app goes to the `user.events` topic, and three consumers in the API read it
independently:

| Consumer (group) | Keeps |
|---|---|
| `EventSink` (`tangent-event-sink`) | every event, in `interaction_events` |
| `KnowledgeUpdater` (`tangent-knowledge`) | what signed-in people say, view, read, skip and finish, in `user_concept_evidence`; from that, `p_known` |
| `TrendingCounter` (`tangent-trending`) | interest per concept and hour in Redis, for 7 days: `GET /api/trending?hours=24` |

Replaying events is safe. The sink keeps one row per event id, knowledge is worked out from the last
time each kind of thing happened, and a person counts once per concept, action and hour in trends.
Events that can't be read are parked on `user.events-dlt`. The topic keeps a month (`make topics` sets
that), so a replay repairs recent knowledge and trends. `interaction_events` keeps all of them, except
those of deleted accounts.

```bash
make lag             # how far behind each consumer is; as a page: http://localhost:8088/groups
make replay-events   # read everything again: stop the API, run this, start the API
```

### Facts from Wikidata

Trails follow what Wikipedia readers click, which leaves little-read concepts with few next steps.
`make relations` adds typed facts between concepts (Kitty Wells *influenced* Dolly Parton, Kenny
Moore II *plays for* the Indianapolis Colts) as a second kind of edge:

```bash
make relations        # needs the V10 migration, so start the API once first; resumable, ~20 min
make relation-edges   # rebuild the edges only (under a minute): after `make clickstream`, `hygiene` or `embed`
```

The facts go to `concept_relations` (705K, from about 60 hand-picked Wikidata properties; "eye colour"
and "speaks English" are not next steps). Trail edges are made from them, both ways round, only for
concepts with fewer than 10 click edges, and count for more the fewer clicks a concept has. An edge's
weight is its relation's strength times the similarity of the two summaries. Restart the API to
load them.

| | Clicks only | With facts |
|---|---|---|
| Concepts with fewer than 5 next steps | 11,933 | 7,760 |
| Concepts with none | 440 | 186 |
| 300 random concepts with < 5 click edges: no trail possible | 16 | 7 |
| The 284 of those with a trail both times: trails with an off-topic step | 228 | 226 |
| 50 evaluation seeds: trails with an off-topic step | 13 | 13 |

So facts give obscure concepts somewhere to go, but don't make their trails more coherent: those
still wander far more often than trails from well-read concepts. Three of the 50 evaluation trails
changed.

### Onboarding

New visitors are offered `/welcome`: pick interests, then sort 15 topics into "Know it" and "New to
me" by swiping, tapping or arrow keys. The topics are hand-picked in
`services/api/src/main/resources/onboarding.json`: 17 interests with 15 topics each, from famous to
obscure, dealt evenly. They are Wikipedia titles; one that isn't a usable concept is passed over.

It works signed out. The answers wait on the device and go to the account at sign-in
(`PUT /api/me/onboarding`): interests to `user_interests`, and topics to `user_concept_knowledge` as
`p_known` 0.9 or 0.1.

### What someone knows

`KnowledgeModel` estimates `p_known`, how likely a signed-in person is to know a concept. All its
numbers are judgement calls until there are enough people to fit them to.

- **Directly:** their last answer sets it ("Know it" 0.9, "New to me" 0.1, neither 0.2). What they do after
  that adds to it: a card viewed a little, finishing its trail a bit more, opening the article or media
  most. A card left within 1.5 seconds counts as skipped and adds nothing.
- **By association:** some of that carries over to linked concepts with similar summaries, up to 0.53.
  These estimates are worked out per request and not stored.
- **Frontier** (`GET /api/me/frontier`): concepts they probably don't know, next to ones they do, but not
  nearly the same thing. They come from two places: links in the graph, and a vector search (pgvector, HNSW)
  for the 30 concepts closest in meaning to each of the last 20 they know something about. Ones found only by
  meaning count for less, because some just share a word (Alonzo Church, George Church).

Vector search, measured on a laptop with 193K embeddings: 97% of what an exact search finds (recall@30, 40 random
concepts), in 10 ms instead of 178 ms each, both on one core. For 500 random concepts, it raised the median number of possible next
topics from 7 to 34, and the concepts with fewer than 3 dropped from 90 to 1. Whether readers prefer
them isn't known yet: that takes readers.

For someone signed in, trails cost extra for steps they may already know (`trails.novelty-weight`).
Signed out, everyone gets the same trail.

```bash
make knowledge   # per account: knowledge, frontier, start screen, and trails with and without the novelty cost
```

### Which similar topic comes next

A vector search finds topics close in meaning, but can't tell a good next step from one that shares a word. A LightGBM
ranker (LambdaMART, `services/ml/tangent_ml/next_click`) orders them by what Wikipedia's readers click. It was trained on
[clickstream](https://dumps.wikimedia.org/other/clickstream/) for October 2026, and tested on November's, on 4,349
topics it was not trained on. Each has 30 candidates: its nearest topics by meaning.

| Order | NDCG@10 | First one was clicked by readers |
|---|---|---|
| Closest in meaning | 0.611 | 67% |
| Most popular | 0.307 | 30% |
| Mentioned in either summary, then closest | 0.749 | 82% |
| **Ranker** | **0.790** | **87%** |

The gain over the best simple rule is 0.037 to 0.046 (95% interval). Topics that nobody clicked a candidate from (13%) say
nothing about order and are left out. The ranker never sees clicks between articles, only the two summaries, Wikidata facts,
direct visits and similarity.

It learned what readers in general do, not what one person likes; that part comes from the knowledge above. In the app it only
orders topics found by meaning (`POST /next-clicks`, 600 candidates in about 50 ms). Those are mostly ones readers
do **not** often go to from there, so the table doesn't measure how good the suggestions are. If the ML service is
down, only closeness counts.

```bash
make next-click MONTH=2026-10 NEXT=2026-11   # train and compare (two ~450 MB downloads); SAVE=1 keeps it if it beats every rule
```

### The start screen's trails

`GET /api/feed` returns up to 10 ready-made trails as JSON from Redis.

- **Overnight** (`TrailPool`): a trail from each of the 255 onboarding topics. The API checks every minute
  whether today's pool exists, and a day starts at 3 am, so a laptop that was asleep catches up. Signed-out
  readers get a daily selection of 10, spread over interests.
- **Signed in** (`FeedService`): up to 5 new trails from their frontier (2 of them found by meaning, "Similar to
  ..."), up to 5 from the pool that match their
  interests, then the daily selection. Topics they have already read or know are left out. It is made
  again on the first request after their knowledge, their interests or the day changes.
- The same steps always get the same trail id, so nightly runs don't fill the database.
- No bridges are written ahead of time, because each one costs money. They are written when a trail is opened.

### Learning the order

Which trails come first is decided by hand-written rules until a trained ranker beats them.

- **What it learns from:** the API records every list it offers with each trail's features (`feed_lists`,
  `TrailFeatures`). The app reports how far down the reader looked (`feed_view`: on screen for a second) and
  what they opened (`feed_open`). Labels: 0 passed over, 1 opened, 2 finished, 3 saved from.
- **Training** (`services/ml/tangent_ml/ranker`): LightGBM LambdaMART, compared by NDCG@10 with the order people
  were shown, always on readers it was not trained on. The shown order has a head start, because people open
  what is on top.
- **The bar:** at least 200 lists that something was opened from, by at least 20 readers, and a 95% interval
  of the gain entirely above zero. A ranker that doesn't clear it can't be switched on.
- **Serving:** the API asks the ML service (`POST /rank`) when it makes a signed-in reader's start screen. If the
  service is down, the hand-written order is used. Signed-out readers keep the daily selection.

```bash
make ranker         # train and compare; USE=1 switches it on if it wins
make ranker-off     # back to the hand-written order
make ranker-sim     # check the training and the bar on made-up readers
```

With made-up readers, 20 runs each: random clicks never cleared the bar; a clear common taste always did at
200 lists; a weak one did in 4 of 20 runs at 200 lists, 17 at 500 and 20 at 1,500.

### Experiments

Whether people really prefer a ranker's order (b) to the hand-written one (a) takes a test on signed-in readers:

- **`interleave`** (the default): everyone gets one list in which both orders take turns picking, and chance
  decides who picks first. What people open shows which order they prefer. Needs the fewest readers, but can only
  compare orders.
- **`split`:** a hash of the account and the test's name puts each reader in one of two groups for the whole
  test. Compares how many trails they finish.

```bash
make experiment-start NAME=first-ranker          # KIND=split, READERS=50; SAME=1 compares a with itself
make experiment                                  # how it is going, and the result once there is one
make experiment-stop                             # USE=1 switches the ranker on for everyone if it won
make experiment-sim                              # check the tests on made-up readers
```

Only a ranker that passed `make ranker` can be tested, one test at a time. How many readers count is fixed at the
start (200 interleaved, 710 split), each for 7 days from the first list they see, and **there is no result before
that**. With made-up readers and two identical orders, looking after every 10 readers and stopping at a winner found
one in 19% of tests; waiting found one in about 5%, as it should. The report also warns if the groups are too uneven
to be chance, or if lists went without the ranker because the ML service was down.

How often a better order was noticed, in 1,000 tests each on made-up readers. "A bit" is 1.4 finished trails per
reader instead of 1.1, "much" is 1.8:

| Readers | A bit better: interleave | split | Much better: interleave | split |
|---|---|---|---|---|
| 50 | 22% | 11% | 82% | 37% |
| 100 | 41% | 20% | 98% | 59% |
| 200 | 70% | 34% | 100% | 91% |
| 710 | 100% | 84% | 100% | 100% |

### Limits and safety

- **LLM spending** stops for the day (UTC) at `LLM_DAILY_BUDGET_USD`, $0.10 by default: about 25 new trails. After
  that, trails still work, and new connections have no text until tomorrow (`tangent_ml/budget.py`). The hard stop
  is the credit limit on the OpenRouter key itself.
- **Requests:** 300 a minute per address, of which 20 new trails, and at most 256 KB each (`RateLimitFilter`). On by
  default; `make api` turns it off for load tests.
- **Ports:** Postgres, Redis, Redpanda, its console and the ML service answer only on this computer. The API is open
  to the network, so a phone can reach it.
- **Status pages:** only `/actuator/health`, which says up or down.
- **Events** sent without signing in can't be filed under someone's account.
- **Privacy page:** `/privacy` in the app says what is stored. Change it when that changes.

### Sign-in

Optional: everything works signed out. Supabase signs people in with Google, and the API checks the
token it issues (`SecurityConfig`). An account gets a row in `users` (Google name, no email) and its
events are filed under it, with the device id kept in `props.deviceId`. To set it up:

1. Create a Supabase project (free) and put its URL and publishable key in `.env`.
2. In Google Cloud, create an OAuth client of type *Web application* whose redirect URI is the
   callback URL on Supabase's Google provider page. Paste its ID and secret into that page.
3. In Supabase, under Authentication → URL Configuration, allow `http://localhost:8081/**`; for a
   phone, also `exp://**` (Expo Go through `make phone`, development only) and `tangent://**` (a build of the app).
4. In Supabase's SQL Editor, run [delete_account.sql](infra/supabase/delete_account.sql) once, so people can
   delete their account.
5. Restart the API and the app.

**Deleting an account** (`DELETE /api/me`) removes the user, their events and everything worked out from
them, including events their device sent before signing in, unless someone else signed in on it too. The app
then removes the sign-in at Supabase and what's on the device. The event log can't delete single events, so
`deleted_ids` keeps the random ids for 60 days, longer than the log, and a replay skips them.

New API paths need a sign-in unless `SecurityConfig` lists them as open.

### Papers

`make openalex` (with `make api` running) fetches the 100 most-cited English papers in each of
OpenAlex's 252 research areas, from art history to machine learning: about 25K papers in 254
requests, under 3 minutes. The API's ContentLoader stores them in `content_items`. Abstracts are
kept only when openly licensed (CC BY, BY-SA, CC0: about 6%); every paper has a one-line
description ("Article (1975) by Laura Mulvey in Screen, cited 11,671 times") and its year,
authors, citations, topic and OpenAlex's Wikidata tags in `raw.meta`. The tags are hints for the
entity linker (task 2.5), not links: they come from a retired classifier.

### Museum objects

`make museums` (with `make api` running) adds CC0 objects with images to `content_items`:

- **Smithsonian** (~4 min): a set number from each of 12 museums, one object per title. Needs a free
  key from https://api.data.gov/signup as `SMITHSONIAN_API_KEY` in `.env`. Curators' text is kept
  when the record itself is CC0, not just its image.
- **The Met** (~1.5 h, no key): every highlight, then 200 from each department, public domain only.
  Its firewall refuses more than about one request a second, whatever the docs say. Ctrl-C and
  re-run to resume. Its Wikidata ids for the object, artist and subjects are kept as linker hints.

### Videos

`make youtube` (with `make api` running) adds video details to `content_items`: the newest 1,000
uploads of 188 hand-picked channels (4,000 for 13 interview and trailer ones), educational ones plus official film, TV, sport and
music ones, since most widely read topics are people and films. It needs `YOUTUBE_API_KEY` in
`.env`; no billing account. Only public, embeddable videos of 90 seconds or more are kept.

- **Quota:** YouTube allows 100 searches a day but 10,000 units of other calls, so this lists
  channels (2 units per 50 videos) instead of searching. A run stops at 8,000 units a day, counted
  in `services/ingest/.state/youtube-units.json`; re-run the next day to resume.
- **30 days:** YouTube doesn't allow keeping its data longer without a refresh. The `youtube-refresh`
  container, started by `make up`, checks videos daily once they are 20 days old, and deletes those that are
  gone or private. It costs 1 unit per 50 videos, about 2,250 for all of them. The API stores the results, so
  it must be running (`make api`). A video not confirmed for 30 days isn't shown. `make youtube-refresh` runs
  it now; `docker compose logs youtube-refresh` shows what it did.
- **Coverage:** `make video-coverage` reports how many of the top 2,000 concepts a video title names:
  62% with the current 112K videos.

### Linking content to concepts

`make linker` (with `make api` running) reads every source topic except Wikipedia's and decides
which concepts each paper, object or video is about; the API stores the links in
`content_concepts`. It keeps running and links new items as connectors produce them. First run
`make aliases` once, so the linker and the search box know other names for concepts ("JFK", "Farrokh Bulsara").

For each item it looks for concept names (titles and Wikidata aliases) in its title, makers,
subjects and tags, takes the Wikidata ids its source gave (the Met's artists), and adds the
concepts whose embeddings are nearest the item's. Each candidate needs a minimum similarity
between the item's embedding and the concept's, set by the evidence: lower for a person's full
name in a title, higher for a common word like "Blood", highest for meaning alone. A name several
concepts share goes to the closest. `make linker-sample` prints decisions to read.

Candidates that fall short go unlinked, unless `LINKER_LLM=true` in `.env` lets an LLM read the
item and pick among its near misses (about $0.00003 per item, ~$3 for all 158K). Restart the linker after `make embed` or
`make aliases`, since it loads concepts when it starts.

First full run: half of the 158K items got at least one concept, 31,757 concepts have content,
and about 55 of 60 random links read right. Video tags are not used (uploaders paste the same
keywords on every video), nor are names in a fifth or more of a channel's titles ("Hot Ones",
"Weekend Update"): they name the show, not the topic.

**Measured** on 300 hand-labelled items (`make linker-eval`, details in
[evals/entity_linking](evals/entity_linking/results-2.6.md)):

| | Precision | Recall |
|---|---|---|
| Rules only (the default) | 0.94 | 0.39 |
| Rules + LLM (`LINKER_LLM=true`) | 0.83 | 0.73 |
| Target | 0.85 | 0.70 |

The rules are precise but strict: most right topics they miss are only "near in meaning", where
right and wrong candidates score alike, so no similarity bar separates them (lowering the word and
tag bars added as many wrong links as right). Reading does: the LLM brings recall past the target,
at precision just under it. The default stays rules-only until the full LLM run is approved.

### Mixed-media trails

Each trail step shows one linked video, paper or museum object when it has one. The API picks them
(`MediaPicker`): the most confident links overall, mixing at least two kinds when the trail's steps
allow it, and no item twice. Only links with confidence ≥ 0.6 are shown: in the 2.6 eval, 99% of
those were right, against 85% of the ones below. The trail search also gives a small bonus to a step
that brings a kind the trail lacks (`tangent.trails.media.kind-bonus`).

<p>
<img src="docs/screenshots/trail-video.jpg" width="240" alt="Black hole card with a PBS Space Time video">
<img src="docs/screenshots/trail-paper.jpg" width="240" alt="Supermassive black hole card with a paper">
<img src="docs/screenshots/trail-object.jpg" width="240" alt="Constantine the Great card with a Met portrait head">
</p>

Example trails (6 steps, items in brackets):

- **Black hole** [video, PBS Space Time] → Supermassive black hole [paper, Ferrarese & Merritt] →
  Sagittarius A\* [video] → Event Horizon Telescope [paper, first M87 results] → Messier 87 [video] →
  Astrophysical jet
- **Ancient Rome** [video] → Roman Empire [video, toldinstone] → Byzantine Empire [video] →
  Constantine the Great [object, Met marble portrait head] → Tetrarchy [video] → Diocletian
- **Eadweard Muybridge** [object, Smithsonian] → Collodion process → Tintype [video, The Met] →
  Daguerreotype [object] → Louis Daguerre [object, National Portrait Gallery] → Nicéphore Niépce

On the 50 evaluation seeds (`pipelines/offline/eval_trails.py`, 7 steps):

| Kind bonus | Steps with an item | Trails with 2+ kinds | Trails with an off-topic step |
|---|---|---|---|
| 0 | 48% | 30 | 11 |
| **1.0 (default)** | **50%** | **34** | **13** |
| 2.0 | 51% | 41 | 16 |

Two kinds can't always be had: near Taylor Swift, Sushi or the Olympics nearly every linked item is
a video (19.7K concepts have only videos, 2.7K papers, 2K objects). A bigger bonus reaches more
trails but bends them off-topic (Bloom filter → … → Mathematical object), so it stays at 1.0.

Cards link out: a video opens on YouTube, a paper at its publisher, an object at its museum. Nothing
is played or copied in the app, and the home screen links YouTube's Terms of Service and Google's
Privacy Policy, as YouTube's API terms ask.

## Running it as a server

```bash
make server         # the whole site: web app, API, ML service, database, HTTPS, nightly backups
make server-check   # check it from outside
```

This is what a real server runs (`docker-compose.server.yml`), and it works on a laptop too, next to the
development setup, with its own empty database. The first run makes `.env.server` with a random database
password and the keys from `.env`. Then:

- **Address:** `SITE_ADDRESS` in `.env.server`. For a real name, Caddy gets a certificate by itself. For
  `localhost` it signs its own, which browsers warn about. If ports 80 and 443 are taken, change `HTTP_PORT` and
  `HTTPS_PORT`.
- **Only Caddy is reachable.** It serves the web app and passes `/api` on, so both share an address. `/health`
  says whether the API is up.
- **AI text** uses the OpenRouter key, up to `LLM_DAILY_BUDGET_USD` a day. Set that to 0 to spend nothing.
- **Memory:** about 2 GB with the full data, so a 4 GB server is enough.

**Backups** go to `backups/` every day and are kept for a week: about 420 MB and 20 seconds each. They hold
people's data, so treat them like the database. `make server-backup` makes one now, and
`make server-restore FILE=backups/...` replaces the database with one, in about four minutes. That first backs
up the current database, keeps accounts deleted since then deleted, and reads the last month's events again.

To fill a new server with the data on the laptop:

```bash
docker compose exec -T postgres pg_dump -U tangent -Fc -Z zstd:3 --no-owner tangent > backups/laptop.dump
make server-restore FILE=backups/laptop.dump
```

## On AWS

One server runs the setup above, and every merge to `main` updates it. It's made for AWS's **Free plan**, where
credits pay and the card isn't charged. `make aws-apply`, `aws-settings` and `aws-on` refuse to run on a paid account.

| | Uses credits |
|---|---|
| Server on (`c7i-flex.large`, 4 GB) | about $2 a day |
| Server off (disk, address, images, backups) | about $6 a month |

So switch it on when you need it. It also backs up and switches itself off every night at 3:00 Toronto time;
`auto_stop = false` in `infra/aws/terraform.tfvars` turns that off. Emails arrive once $10, $20 and $40 of
credits are used in a month.

**Never click "Activate advanced features" or "Upgrade plan" in AWS Settings, and don't enable AWS Organizations or
IAM Identity Center:** these can end the Free plan.

### Setting it up (once)

```bash
brew install awscli hashicorp/tap/terraform
aws login --region us-east-2   # your normal AWS sign-in, then your project; there are no keys to store
make aws-plan        # what it would create
make aws-apply       # shows it again and asks before creating anything
make aws-settings    # sends the secrets from .env, and makes a database password
make aws-github      # lets GitHub deploy
```

The setup is in `us-east-2` (Ohio), because accounts from AWS's new sign-up get one region, chosen by AWS. If yours is
another one, put `AWS_REGION=...` before the `make aws-...` commands. These accounts have no root user, and can't have
extra users that sign in to the AWS website: turn on MFA for your own sign-in in AWS Settings.

Then, on GitHub, run the newest CI run on `main` again ("Re-run all jobs"), which deploys. Once `make aws-status` shows the
server on and the site opens, `make aws-copy-data` replaces its empty database with the laptop's.

The address is made from the server's IP (`https://1-2-3-4.sslip.io`). For your own name, set
`site_address = "..."` in `terraform.tfvars`, point the name at the IP (`terraform -chdir=infra/aws output ip`), and run
`make aws-apply`, then `make aws-off` and `make aws-on`. Either way, add the address to the redirect URLs in Supabase.

### Day to day

```bash
make aws-on                # a few minutes; installs the newest release
make aws-off               # backs up first
make aws-status            # plan, credits left, server, newest backup
make aws-logs
make aws-restore FILE=backups/...   # without FILE it lists them
make aws-backup-download   # keep a copy outside AWS: when the credits or six months run out, the account closes
make aws-destroy           # delete everything
```

### How it works

- **Deploying:** after a merge, once every check passes, GitHub builds the images, stores them (ECR) with the
  release (S3), and tells the server to install it. If the new release doesn't start, the server goes back to the
  last good one. If the server is off, it installs the release when it's switched on.
- **Access:** there are no stored AWS keys. GitHub signs in with a short-lived token that only works from this
  repository's `main` branch. There's no SSH; `make aws-shell` goes through AWS (it needs `brew install --cask session-manager-plugin`).
- **Secrets** are in Parameter Store, and never in Git or Terraform's state.
- **Backups** are copied to S3 every hour if there's a new one, and kept for a week. The server can add them but not delete them.
- **Rehearsal:** on every pull request, `infra/aws/tests/rehearse.sh` practises all of this on a GitHub machine with a simulated AWS.
- **AI text** is off (`llm_daily_budget_usd = 0`).

## Tests

```bash
make test        # Spring tests need Docker running (Testcontainers)
```

## Data licensing

Wikipedia text is CC BY-SA 4.0 (attribute, share-alike). Wikidata, OpenAlex metadata and museum
open-access items are CC0. YouTube is embed-only. Never rehost content from other sources: show a
summary and link out.
