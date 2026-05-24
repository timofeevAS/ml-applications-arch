from __future__ import annotations

import logging
from collections import defaultdict, deque
from datetime import timedelta
from typing import Deque

from core.ml_client import MLInferenceClient
from core.models import MeasurementMessage, RecoveryJobMessage
from core.repo import MeasurementsRepo

logger = logging.getLogger(__name__)


class StreamRecoveryWorker:
    """
    Stream worker для восстановления пропусков в потоке измерений.

    Worker получает новые measurement-сообщения, сохраняет их в БД,
    копит небольшой буфер по каждому sensor_id и восстанавливает пропуски,
    если между соседними точками обнаружен временной разрыв.
    """

    def __init__(
        self,
        repo: MeasurementsRepo,
        ml_client: MLInferenceClient,
        expected_step_seconds: int,
        buffer_size: int,
        model_name: str = "binned_daily_seasonal_profile_imputer",
        model_version: str = "latest",
    ) -> None:
        self.repo = repo
        self.ml_client = ml_client
        self.expected_step = timedelta(seconds=expected_step_seconds)
        self.model_name = model_name
        self.model_version = model_version
        self.buffers: dict[str, Deque[MeasurementMessage]] = defaultdict(
            lambda: deque(maxlen=buffer_size)
        )

    def handle(self, measurement: MeasurementMessage) -> None:
        logger.info(
            "Processing stream measurement sensor_id=%s measured_at=%s value=%s",
            measurement.sensor_external_id,
            measurement.measured_at.isoformat(),
            measurement.value,
        )

        # Сначала сохраняем реальное измерение.
        self.repo.save(measurement)

        buffer = self.buffers[measurement.sensor_external_id]

        if buffer:
            previous = buffer[-1]
            self._recover_gap_if_needed(
                previous=previous,
                current=measurement,
                context=list(buffer),
            )

        buffer.append(measurement)

    def _recover_gap_if_needed(
        self,
        previous: MeasurementMessage,
        current: MeasurementMessage,
        context: list[MeasurementMessage],
    ) -> None:
        actual_delta = current.measured_at - previous.measured_at

        if actual_delta <= self.expected_step:
            return

        missing_start = previous.measured_at + self.expected_step
        missing_end = current.measured_at - self.expected_step

        if missing_start > missing_end:
            return

        logger.info(
            "Detected stream gap sensor_id=%s start=%s end=%s delta=%s",
            current.sensor_external_id,
            missing_start.isoformat(),
            missing_end.isoformat(),
            actual_delta,
        )

        values = self._build_values_with_gap(
            context=context,
            previous=previous,
            current=current,
            missing_start=missing_start,
            missing_end=missing_end,
        )

        job = RecoveryJobMessage(
            job_id=f"stream-{current.sensor_external_id}-{missing_start.isoformat()}",
            sensor_id=current.sensor_external_id,
            start_time=missing_start,
            end_time=missing_end,
            model_name=self.model_name,
            model_version=self.model_version,
        )

        restored_points = self.ml_client.recover(job=job, values=values)

        self.repo.save_recovered_points(
            sensor_external_id=current.sensor_external_id,
            points=restored_points,
        )

        logger.info(
            "Finished stream gap recovery job_id=%s restored_points=%s",
            job.job_id,
            len(restored_points),
        )

    def _build_values_with_gap(
        self,
        context: list[MeasurementMessage],
        previous: MeasurementMessage,
        current: MeasurementMessage,
        missing_start,
        missing_end,
    ) -> list[dict]:
        values = [
            {
                "timestamp": item.measured_at.isoformat(),
                "value": item.value,
                "is_recovered": False,
                "metadata": item.metadata,
            }
            for item in context
        ]

        current_missing_time = missing_start

        while current_missing_time <= missing_end:
            values.append(
                {
                    "timestamp": current_missing_time.isoformat(),
                    "value": None,
                    "is_recovered": False,
                    "metadata": {
                        "gap_source": "stream_worker",
                    },
                }
            )
            current_missing_time += self.expected_step

        values.append(
            {
                "timestamp": current.measured_at.isoformat(),
                "value": current.value,
                "is_recovered": False,
                "metadata": current.metadata,
            }
        )

        return sorted(values, key=lambda item: item["timestamp"])