from datetime import datetime
from typing import Any  # noqa: F401

from pydantic import BaseModel, Field


class SensorResponse(BaseModel):
    """
    id      номер датчика
    name    название для интерфейса
    source  источник данных
    unit    единица измерения
    """
    id: int
    name: str
    source: str
    unit: str | None = None


class SensorReadingResponse(BaseModel):
    """
    timestamp     время измерения
    value         значение датчика; None означает пропуск
    is_recovered  было ли значение восстановлено моделью
    metadata      дополнительная информация о значении
    """
    timestamp: datetime
    value: float | None
    is_recovered: bool
    metadata: dict[str, Any] = Field(default_factory=dict)

class SensorSummaryResponse(BaseModel):
    """
    sensor_id             номер датчика
    points_count          всего точек
    missing_count         количество пропусков
    recovered_count       количество восстановленных значений
    not_recovered_count   количество ещё не восстановленных пропусков
    """
    sensor_id: int
    points_count: int
    missing_count: int
    recovered_count: int
    not_recovered_count: int

