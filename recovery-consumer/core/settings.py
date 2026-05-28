from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    kafka_bootstrap_servers: str = Field(
        default="localhost:9092",
        alias="KAFKA_BOOTSTRAP_SERVERS",
    )
    kafka_topic: str = Field(default="measurements", alias="KAFKA_TOPIC")
    kafka_group_id: str = Field(default="recovery-consumer", alias="KAFKA_GROUP_ID")
    db_dsn: str = Field(
        default="host=localhost port=15432 dbname=tsdb user=user password=password",
        alias="DB_DSN",
    )

    recovery_kafka_topic: str = Field(
        default="recovery-jobs",
        alias="RECOVERY_KAFKA_TOPIC",
    )
    recovery_kafka_group_id: str = Field(
        default="recovery-workers",
        alias="RECOVERY_KAFKA_GROUP_ID",
    )

    stream_expected_step_seconds: int = Field(
        default=1,
        alias="STREAM_EXPECTED_STEP_SECONDS",
    )

    stream_buffer_size: int = Field(
        default=500,
        alias="STREAM_BUFFER_SIZE",
    )

    stream_context_size: int = Field(
    default=30,
    alias="STREAM_CONTEXT_SIZE",
    )

    stream_poll_interval_seconds: int = Field(
        default=2,
        alias="STREAM_POLL_INTERVAL_SECONDS",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
