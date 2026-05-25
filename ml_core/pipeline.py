from __future__ import annotations

from datetime import datetime
from typing import Any

# TODO: сейчас просто заглушка.
class RecoveryPipeline:
    """
    Единая точка входа в ML-прослойку для восстановления пропусков.

    Внешние сервисы не должны напрямую создавать модели,
    вызывать fit/predict или знать внутреннюю стратегию восстановления.
    """

    def recover(
        self,
        sensor_id: str,
        start_time: datetime,
        end_time: datetime,
        values: list[dict[str, Any]],
        model_name: str,
        model_version: str = "latest",
        metadata: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Восстанавливает значения временного ряда.

        Пока это минимальная заглушка интерфейса.
        Позже здесь будет:
        - подготовка TimeSeriesInput;
        - выбор модели;
        - загрузка модели по версии;
        - применение стратегии восстановления;
        - возврат восстановленных точек.
        """

        if start_time and end_time:
            result: list[dict[str, Any]] = []

            for point in values:
                point_value = point.get("value")
                is_recovered = point_value is None
                
                if point_value is not None:
                    pass

                recovered_point = {
                    **point,
                    "value": 0 if is_recovered else point_value,
                    "is_recovered": is_recovered,
                    "metadata": {
                        **point.get("metadata", {}),
                        "sensor_id": sensor_id,
                        "model_name": model_name,
                        "model_version": model_version,
                        "pipeline_mode": "stub",
                        **(metadata or {}),
                    },
                }

                result.append(recovered_point)
                
            return result
        
        return [
            {
                "timestamp": start_time.isoformat(),
                "value": 0,
                "metadata": {
                    "sensor_id": sensor_id,
                    "model_name": model_name,
                    "model_version": model_version,
                    "pipeline_mode": "stub",
                    **(metadata or {}),
                },
            }
        ]