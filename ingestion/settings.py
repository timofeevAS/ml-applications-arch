from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


SERVICE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    kafka_bootstrap_servers: str = Field(default="localhost:9092", alias="KAFKA_BOOTSTRAP_SERVERS")
    kafka_topic: str = Field(default="measurements", alias="KAFKA_TOPIC")
    polling_seconds_timeout: int = Field(default=10, ge=1, alias="POLLING_SECONDS_TIMEOUT")
    digitraffic_sources: dict[int, Path] = Field(default_factory=dict, alias="DIGITRAFFIC_SOURCES")

    model_config = SettingsConfigDict(
        env_file=(SERVICE_DIR.parent / ".env", SERVICE_DIR / ".env"),
        extra="ignore",
        env_file_encoding="utf-8",
    )


settings = Settings()
