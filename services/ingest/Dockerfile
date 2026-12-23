# Keeps YouTube's data fresh (youtube_refresh.py). The connectors run from here too, if needed.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY tangent_ingest tangent_ingest
CMD [".venv/bin/python", "-u", "-m", "tangent_ingest.youtube_refresh", "--daily"]
