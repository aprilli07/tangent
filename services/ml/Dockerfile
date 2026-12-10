FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-dev --no-install-project
COPY tangent_ml tangent_ml
RUN uv sync --no-dev
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "tangent_ml.main:app", "--host", "0.0.0.0", "--port", "8000"]
