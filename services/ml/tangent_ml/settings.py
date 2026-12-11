from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Always the repo-root .env of this project, never one found relative to the current directory.
REPO_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ENV, extra="ignore")

    openrouter_api_key: str = ""
    llm_model: str = "google/gemini-2.5-flash-lite"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    database_url: str = "postgresql://tangent:tangent@localhost:5432/tangent"
    # Concurrent OpenRouter calls; a trail prefetches up to 6 bridges at once.
    llm_max_concurrency: int = 8


settings = Settings()
