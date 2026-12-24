from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Always the repo-root .env of this project, never one found relative to the current directory.
# None in the Docker image, which has no repo around it and gets its settings from the environment.
_folders = Path(__file__).resolve().parents
REPO_ENV = _folders[3] / ".env" if len(_folders) > 3 else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ENV, extra="ignore")

    openrouter_api_key: str = ""
    llm_model: str = "google/gemini-2.5-flash-lite"
    llm_daily_budget_usd: float = 0.10  # about 130 bridges, or 25 new trails; see budget.py
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    database_url: str = "postgresql://tangent:tangent@localhost:5432/tangent"
    # Concurrent OpenRouter calls; a trail prefetches up to 6 bridges at once.
    llm_max_concurrency: int = 8
    # Judge each new bridge before storing it (task 1.9): ~$0.8 per 1K bridges instead of ~$0.05,
    # in the background like generation. Off stores the generator's text unchecked.
    judge_bridges: bool = True
    # When a bridge can't be written from the two summaries, try again with passages from the full articles (rag/).
    bridge_passages: bool = True
    kafka_bootstrap: str = "localhost:19092"
    # Entity linker (task 2.5): the topics it reads and the one it writes.
    linker_topics: str = "raw.content.openalex,raw.content.met,raw.content.smithsonian,raw.content.youtube"
    linker_output: str = "content.linked"
    # Ask an LLM about items whose best candidates fall just short of the bar. Off: they stay unlinked.
    linker_llm: bool = False


settings = Settings()
