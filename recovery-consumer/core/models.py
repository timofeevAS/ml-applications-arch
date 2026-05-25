from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any # noqa: F401

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


logger = logging.getLogger(__name__)


class SensorIdentity(BaseModel):
    source: str
    name: str
    unit: str

    model_config = ConfigDict(frozen=True)


class MeasurementMessage(BaseModel):
    sensor_external_id: str = Field(alias="sensor_id")
    measured_at: datetime = Field(alias="timestamp")
    value: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict, alias="value_metadata")

    model_config = ConfigDict(frozen=True, populate_by_name=True)

    @field_validator("sensor_external_id")
    @classmethod
    def validate_sensor_external_id(cls, value: str) -> str:
        if not value:
            raise ValueError("sensor_id must not be empty.")
        return value

    @field_validator("measured_at")
    @classmethod
    def validate_measured_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            logger.info("Timestamp has no timezone, assuming UTC timestamp=%s", value.isoformat())
            return value.replace(tzinfo=UTC)
        return value

    @field_validator("metadata", mode="before")
    @classmethod
    def normalize_metadata(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("value_metadata must be an object.")
        return value

    @property
    def sensor(self) -> SensorIdentity:
        source, raw_name = parse_sensor_external_id(self.sensor_external_id)
        unit = self.metadata.get("unit")

        return SensorIdentity(
            source=source,
            name=f"sensor_{raw_name}",
            unit=str(unit) if unit else "unknown",
        )

    @classmethod
    def from_json(cls, raw: bytes | str) -> MeasurementMessage:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")

        data = json.loads(raw)
        return cls.model_validate(data)
    
class RecoveryJobMessage(BaseModel):
    job_id: str
    sensor_id: str
    start_time: datetime
    end_time: datetime
    model_name: str = "gap_aware_regressor"
    model_version: str = "latest"

    model_config = ConfigDict(frozen=True)

    @model_validator(mode="after")
    def validate_time_interval(self) -> "RecoveryJobMessage":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be greater than start_time.")
        return self

    @classmethod
    def from_json(cls, raw: bytes | str) -> "RecoveryJobMessage":
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        data = json.loads(raw)
        return cls.model_validate(data)


class BatchRecoveryJobMessage(BaseModel):
    job_id: int
    sensor_id: int
    input_file: str
    model_name: str = "gap_aware_regressor"
    model_version: str = "latest"

    model_config = ConfigDict(frozen=True)

    @field_validator("input_file")
    @classmethod
    def validate_input_file(cls, value: str) -> str:
        if not value:
            raise ValueError("input_file must not be empty.")
        return value

    @classmethod
    def from_json(cls, raw: bytes | str) -> "BatchRecoveryJobMessage":
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")

        data = json.loads(raw)
        return cls.model_validate(data)


def parse_sensor_external_id(value: str) -> tuple[str, str]:
    if ":" not in value:
        return "unknown", value

    source, name = value.split(":", 1)
    return source.lower(), name
