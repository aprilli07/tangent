.PHONY: up up-all down logs psql topics api ml ingest-wiki backfill backfill-descriptions clickstream hygiene embed eval-trails trail-stats lag replay-events knowledge ranker next-click ranker-off ranker-sim experiment experiment-start experiment-stop experiment-sim test-db openalex museums youtube youtube-refresh video-coverage aliases relations relation-edges linker linker-sample linker-evalset linker-eval loadtest loadtest-feed mobile phone web test server server-down server-logs server-check server-backup server-restore aws-plan aws-apply aws-settings aws-github aws-on aws-off aws-status aws-logs aws-shell aws-copy-data aws-restore aws-backup-download aws-destroy

up:            ## Start Postgres, Redis, Redpanda (+ console on :8088) and the daily YouTube refresh
	docker compose up -d --build postgres redis redpanda redpanda-console youtube-refresh

up-all:        ## Start infra plus API and ML containers
	docker compose --profile app up -d --build

down:
	docker compose --profile app down

logs:
	docker compose logs -f --tail=100

psql:
	docker compose exec postgres psql -U tangent -d tangent

topics:        ## Create Kafka topics used by the pipeline
	docker compose exec redpanda rpk topic create raw.content.wikipedia raw.content.youtube raw.content.openalex raw.content.met raw.content.smithsonian content.linked user.events wiki.recentchange raw.content.wikipedia-dlt -p 3 || true
	@# A month of user events, in daily files so old ones really go. Postgres keeps them all, except deleted people's.
	docker compose exec redpanda rpk topic alter-config user.events --set retention.ms=2592000000 --set segment.ms=86400000

trail-stats:   ## Trails completed per device, and onboarding completion and time, from user events
	@docker compose exec -T postgres psql -U tangent -d tangent -At -c "SELECT json_build_object('userId', user_id, 'trailId', trail_id, 'type', type, 'props', props) FROM interaction_events ORDER BY occurred_at" | python3 pipelines/offline/trail_stats.py

lag:           ## How far each consumer is behind (LAG should be 0); same in the console at :8088/groups
	@docker compose exec -T redpanda rpk group describe -r 'tangent-.*' | awk '/^GROUP /{g=$$2} /^STATE /{s=$$2} /^TOTAL-LAG/{printf "%-30s %-8s %s behind\n", g, s, $$2}'

replay-events: ## Read all user events again from the start (stop the API first; changes nothing if all is well)
	@for i in 1 2 3 4 5 6 7 8 9 10 11 12; do \
	  docker compose exec -T redpanda rpk group describe -r 'tangent-(event-sink|knowledge|trending)' | grep -qE '^STATE +[^E ]' || break; \
	  echo "Waiting for the stopped API to be let go (up to a minute)"; sleep 5; done
	@for g in tangent-event-sink tangent-knowledge tangent-trending; do \
	  docker compose exec -T redpanda rpk group seek $$g --to start | \
	    awk '{print} /non-empty/{bad=1} END{if (bad) print "The API is still running or stopping: stop it, wait, try again"; exit bad}' || exit 1; done

knowledge:     ## What we think each account knows, what's next for them, their start screen, and how it changes their trails
	@cd services/api && ./gradlew -q bootJar && java -jar build/libs/api-0.0.1-SNAPSHOT.jar --server.port=0 --tangent.knowledge.report=true \
	  --tangent.trails.in-memory=false --tangent.trails.nightly-pool=false --tangent.loaders.summary.enabled=false --tangent.loaders.content.enabled=false \
	  --tangent.loaders.links.enabled=false --tangent.loaders.events.enabled=false --logging.level.root=ERROR --spring.main.banner-mode=off

ranker:        ## Train the trail ranker on what people did and compare it with the hand-written order (USE=1 switches it on if it wins)
	cd services/ml && uv run python -m tangent_ml.ranker.train $(if $(USE),--use)

next-click:    ## Train the ranker of similar topics on Wikipedia's clicks: MONTH=2026-10 to learn from, NEXT=2026-11 to test on (SAVE=1 keeps it if it wins)
	@cd pipelines/offline && uv run python -c "from build_clickstream_graph import download; download('$(MONTH)'); download('$(NEXT)')"
	@cd services/ml && uv run python -m tangent_ml.next_click.train $(if $(SAVE),--save) \
	  --before ../../pipelines/offline/data/clickstream-enwiki-$(MONTH).tsv.gz --after ../../pipelines/offline/data/clickstream-enwiki-$(NEXT).tsv.gz

ranker-off:    ## Back to the hand-written order
	cd services/ml && uv run python -m tangent_ml.ranker.train --off

ranker-sim:    ## Check the ranker's training and its bar on made-up readers (touches no data)
	cd services/ml && uv run python -m tangent_ml.ranker.simulate

experiment-start: ## Test the hand-written order against the best ranker: NAME=..., KIND=interleave|split, READERS=n, SAME=1 (both the same)
	cd services/ml && uv run python -m tangent_ml.experiment.run start $(or $(NAME),$(error Give it a name: NAME=...)) --kind $(or $(KIND),interleave) $(if $(READERS),--readers $(READERS)) $(if $(SAME),--same)

experiment:    ## How the latest experiment is going, and its result once enough readers had their week (NAME=... for an older one)
	cd services/ml && uv run python -m tangent_ml.experiment.run report $(NAME)

experiment-stop: ## Stop the running experiment (USE=1 switches the ranker on if it won)
	cd services/ml && uv run python -m tangent_ml.experiment.run stop $(if $(USE),--use)

experiment-sim: ## Check the experiments on made-up readers (touches no data, ~1 min)
	cd services/ml && uv run python -m tangent_ml.experiment.simulate

openalex:      ## Most-cited papers per research area into content_items (~25K, ~3 min; needs `make api`)
	cd services/ingest && uv run python -u -m tangent_ingest openalex

museums:       ## CC0 museum objects with images into content_items (needs `make api`, SMITHSONIAN_API_KEY in .env)
	cd services/ingest && uv run python -u -m tangent_ingest met
	cd services/ingest && uv run python -u -m tangent_ingest smithsonian

youtube:       ## Video details from 188 channels into content_items (~25 min; needs `make api`, YOUTUBE_API_KEY in .env)
	cd services/ingest && uv run python -u -m tangent_ingest youtube

youtube-refresh: ## Check videos not confirmed for 20 days with YouTube now; `make up` does this daily (needs `make api`)
	cd services/ingest && uv run python -u -m tangent_ingest.youtube_refresh

video-coverage: ## How many of the top 2,000 concepts are named in a video's title
	cd pipelines/offline && uv run python video_coverage.py

aliases:       ## Other names for each concept from Wikidata, for the linker (resumable; ~50 min)
	cd pipelines/offline && uv run python -u load_aliases.py

relations:     ## Facts between concepts from Wikidata + trail edges from them (resumable; ~20 min)
	cd pipelines/offline && uv run python -u load_relations.py

relation-edges: ## Rebuild those edges from facts already loaded (~1 min; after clickstream, hygiene or embed)
	cd pipelines/offline && uv run python -u load_relations.py --edges-only

linker:        ## Link papers, objects and videos to concepts as they arrive (needs `make api`; Ctrl-C to stop)
	cd services/ml && uv run --extra models python -u -m tangent_ml.linker

linker-sample: ## Print the linker's decisions for 30 random stored items (SOURCE=youtube to pick one)
	cd services/ml && uv run --extra models python -m tangent_ml.linker.sample $(if $(SOURCE),--source $(SOURCE))

linker-evalset: ## Sample 300 items to hand-label → evals/entity_linking/labels-2.6.xlsx (once)
	cd services/ml && uv run --extra models python -m tangent_ml.linker.evalset build

linker-eval:   ## Score the linker against the filled labels sheet → evals/entity_linking/results-2.6.md
	cd services/ml && uv run --extra models python -m tangent_ml.linker.evalset score

api:           ## Run the Spring Boot API on the host, without request limits (needs `make up`)
	cd services/api && ./gradlew bootRun --args='--tangent.limits.enabled=false'

ml:            ## Run the FastAPI ML service on the host
	cd services/ml && uv run uvicorn tangent_ml.main:app --reload --port 8000

ingest-wiki:   ## Fetch Wikipedia summaries for a few seed titles into Kafka
	cd services/ingest && uv run python -m tangent_ingest wikipedia --titles "Silk Road" "Bloom filter" "Byzantine Empire"

backfill:      ## Fetch summaries for every concept without one (resumable; needs `make api` running)
	cd services/ingest && uv run python -u -m tangent_ingest wikipedia

backfill-descriptions: ## Fetch Wikipedia short descriptions (trail categories) for concepts without one
	cd services/ingest && uv run python -u -m tangent_ingest wikipedia --missing description

clickstream:   ## Download one month of English clickstream and build edges (see pipelines/offline/README.md)
	cd pipelines/offline && uv run python build_clickstream_graph.py

hygiene:       ## Flag lists, dates, summary-less pages and bot traffic; read categories from descriptions
	cd pipelines/offline && uv run python graph_hygiene.py

embed:         ## Embed new or changed summaries with bge-small (resumable; ~25 min for 200K on an M2 GPU)
	cd pipelines/offline && uv run --group embed python -u embed_concepts.py

eval-trails:   ## Generate trails for 50 fixed seeds and report drift/echo (needs `make api` running)
	cd pipelines/offline && uv run python eval_trails.py

loadtest:      ## k6 load test of trail generation, 20 trails/s for 60 s (needs `make api`; RATE=100 to push)
	docker run --rm -i -e API=http://host.docker.internal:8080 -e RATE=$(or $(RATE),20) grafana/k6 run - < loadtest/trails.js

loadtest-feed: ## k6 load test of the start screen, 100 requests/s for 30 s; p95 must stay under 30 ms
	docker run --rm -i -e API=http://host.docker.internal:8080 grafana/k6 run - < loadtest/feed.js

mobile:        ## Expo dev server; scan the QR code with Expo Go
	cd apps/mobile && npx expo start

phone:         ## Same, for a phone on this Wi-Fi: uses the Mac's network name, which sign-in needs
	cd apps/mobile && H=$$(scutil --get LocalHostName).local && \
	EXPO_PUBLIC_API_URL=http://$$H:8080 REACT_NATIVE_PACKAGER_HOSTNAME=$$H npx expo start --go

web:           ## Same app in the browser at http://localhost:8081
	cd apps/mobile && npx expo start --web

test:
	cd services/api && ./gradlew test
	cd services/ml && uv run pytest -q
	cd services/ingest && uv run pytest -q

test-db:       ## The ML tests that need tables, in a database made for them and dropped again (needs `make up`)
	cd services/ml && TEST_DATABASE_URL=postgresql://tangent:tangent@localhost:5432/postgres uv run pytest -q

SERVER = docker compose -f docker-compose.server.yml --env-file .env.server

server:        ## The whole site as on a real server, with HTTPS and nightly backups (settings: .env.server, made the first time)
	@infra/server/init-env.sh
	$(SERVER) up -d --build --wait --wait-timeout 600

server-down:   ## Stop the site; its data stays
	$(SERVER) down

server-logs:
	$(SERVER) logs -f --tail=100

server-check:  ## Check the running site from outside
	@infra/server/smoke.sh

server-backup: ## Back up the site's database to backups/ now (it does so every day, and keeps a week)
	$(SERVER) exec -T backup sh /backup.sh now

server-restore: ## Replace the site's database with a backup: FILE=backups/...
	@infra/server/restore.sh $(or $(FILE),$(error Which one? FILE=backups/...))

aws-plan:      ## What would change on AWS (changes nothing but Terraform's own bucket)
	@infra/aws/aws.sh plan

aws-apply:     ## Create or change the AWS setup; shows the plan and asks first. Free plan only
	@infra/aws/aws.sh apply

aws-settings:  ## Send the server's secrets from .env to AWS
	@infra/aws/aws.sh settings

aws-github:    ## Let GitHub deploy to AWS after each merge
	@infra/aws/aws.sh github

aws-on:        ## Switch the AWS server on
	@infra/aws/aws.sh on

aws-off:       ## Back up, then switch it off, so it uses few credits
	@infra/aws/aws.sh off

aws-status:    ## Plan, credits left, server and newest backup
	@infra/aws/aws.sh status

aws-logs:      ## What the server and the API last said
	@infra/aws/aws.sh logs

aws-shell:     ## A terminal on the server
	@infra/aws/aws.sh shell

aws-copy-data: ## Replace the server's database with the laptop's
	@infra/aws/aws.sh copy-data

aws-restore:   ## Replace the server's database with a backup from S3: FILE=backups/... (none: lists them)
	@infra/aws/aws.sh restore $(FILE)

aws-backup-download:## Keep a copy of the newest backup outside AWS, in backups/aws/
	@infra/aws/aws.sh backup-download

aws-destroy:   ## Delete everything on AWS; asks first
	@infra/aws/aws.sh destroy
