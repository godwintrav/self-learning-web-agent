from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    database_path: Path = Path("data/database/agent.db")
    log_directory: Path = Path("logs")
    headless: bool = False
    max_application_pages: int = Field(default=10, ge=1)


settings = Settings()
