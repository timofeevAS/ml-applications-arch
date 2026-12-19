from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from core.models import RecoveryJobMessage
from core.settings import settings


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


from ml_core.pipeline import RecoveryPipeline  # noqa: E402


class MLInferenceClient:
    """
    Локальный клиент ML-прослойки.

    Recovery worker передает данные в ml_core и получает восстановленные точки.
    """

    def __init__(self) -> None:
        self.pipeline = RecoveryPipeline(model_dir=settings.model_dir)

    def recover(
        self,
        job: RecoveryJobMessage,
        values: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        result = self.pipeline.recover(
            sensor_id=job.sensor_id,
            start_time=job.start_time,
            end_time=job.end_time,
            values=values,
            model_name=job.model_name,
            model_version=job.model_version,
            metadata={
                "job_id": job.job_id,
            },
        )

        return [
            {
                "timestamp": point["timestamp"],
                "value": point["value"],
                "is_recovered": point["is_recovered"],
                "metadata": {
                    "job_id": job.job_id,
                    "model_name": job.model_name,
                    "model_version": job.model_version,
                    "inference_mode": "local_ml_core",
                    **point.get("metadata", {}),
                },
            }
            for point in result
        ]