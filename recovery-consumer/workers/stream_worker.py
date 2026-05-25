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

    Worker слушает поток measurement-сообщений, поддерживает буфер последних
    значений по каждому sensor_id и восстанавливает два типа пропусков:

    1. Отсутствующие timestamp-ы, если между соседними точками есть временной разрыв.
    2. Существующие timestamp-ы, у которых value = None.

    Обычные входящие измерения сохраняются отдельным stream consumer-ом.
    Этот worker сохраняет только восстановленные значения.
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

        buffer = self.buffers[measurement.sensor_external_id]

        if buffer and measurement.measured_at <= buffer[-1].measured_at:
            logger.debug(
                "Skip old or duplicate stream measurement sensor_id=%s measured_at=%s last_buffer_time=%s",
                measurement.sensor_external_id,
                measurement.measured_at.isoformat(),
                buffer[-1].measured_at.isoformat(),
            )
            return

        if buffer:
            previous = buffer[-1]

            self._recover_timestamp_gap_if_needed(
                previous=previous,
                current=measurement,
                context=list(buffer),
            )

        buffer.append(measurement)

        self._recover_null_values_if_needed(
            sensor_id=measurement.sensor_external_id,
            context=list(buffer),
        )

    def _recover_timestamp_gap_if_needed(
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
            "Detected stream timestamp gap sensor_id=%s start=%s end=%s delta=%s",
            current.sensor_external_id,
            missing_start.isoformat(),
            missing_end.isoformat(),
            actual_delta,
        )

        values = self._build_values_with_timestamp_gap(
            context=context,
            current=current,
            missing_start=missing_start,
            missing_end=missing_end,
        )

        job = RecoveryJobMessage(
            job_id=f"stream-timestamp-gap-{current.sensor_external_id}-{missing_start.isoformat()}",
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
            "Finished stream timestamp gap recovery job_id=%s restored_points=%s",
            job.job_id,
            len(restored_points),
        )

    def _recover_null_values_if_needed(
        self,
        sensor_id: str,
        context: list[MeasurementMessage],
    ) -> None:
        null_measurements = [
            measurement
            for measurement in context
            if measurement.value is None
        ]

        if not null_measurements:
            return

        # Для восстановления None нужен хотя бы один известный сосед слева/справа.
        known_values = [
            measurement
            for measurement in context
            if measurement.value is not None
        ]

        if len(known_values) < 2:
            logger.info(
                "Skip null value recovery sensor_id=%s reason=not_enough_known_context null_points=%s known_points=%s",
                sensor_id,
                len(null_measurements),
                len(known_values),
            )
            return

        null_start = min(item.measured_at for item in null_measurements)
        null_end = max(item.measured_at for item in null_measurements)

        logger.info(
            "Detected stream null value gap sensor_id=%s start=%s end=%s null_points=%s",
            sensor_id,
            null_start.isoformat(),
            null_end.isoformat(),
            len(null_measurements),
        )

        values = self._build_values_from_context(context)

        job_end_time = null_end

        if job_end_time <= null_start:
            job_end_time = null_start + self.expected_step

        job = RecoveryJobMessage(
            job_id=f"stream-null-gap-{sensor_id}-{null_start.isoformat()}",
            sensor_id=sensor_id,
            start_time=null_start,
            end_time=job_end_time,
            model_name=self.model_name,
            model_version=self.model_version,
            )

        restored_points = self.ml_client.recover(job=job, values=values)

        # Оставляем только восстановленные точки для timestamp-ов, где value был None.
        null_timestamps = {
            item.measured_at.isoformat()
            for item in null_measurements
        }

        restored_null_points = [
            point
            for point in restored_points
            if point["timestamp"] in null_timestamps
        ]

        self.repo.save_recovered_points(
            sensor_external_id=sensor_id,
            points=restored_null_points,
        )

        self._replace_nulls_in_buffer(
            sensor_id=sensor_id,
            restored_points=restored_null_points,
        )

        logger.info(
            "Finished stream null value recovery job_id=%s restored_points=%s",
            job.job_id,
            len(restored_null_points),
        )

    def _build_values_with_timestamp_gap(
        self,
        context: list[MeasurementMessage],
        current: MeasurementMessage,
        missing_start,
        missing_end,
    ) -> list[dict]:
        values = self._build_values_from_context(context)

        current_missing_time = missing_start

        while current_missing_time <= missing_end:
            values.append(
                {
                    "timestamp": current_missing_time.isoformat(),
                    "value": None,
                    "is_recovered": False,
                    "metadata": {
                        "gap_source": "stream_worker",
                        "gap_type": "timestamp_gap",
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

    def _build_values_from_context(
        self,
        context: list[MeasurementMessage],
    ) -> list[dict]:
        return sorted(
            [
                {
                    "timestamp": item.measured_at.isoformat(),
                    "value": item.value,
                    "is_recovered": False,
                    "metadata": item.metadata,
                }
                for item in context
            ],
            key=lambda item: item["timestamp"],
        )

    def _replace_nulls_in_buffer(
        self,
        sensor_id: str,
        restored_points: list[dict],
    ) -> None:
        if not restored_points:
            return

        restored_by_timestamp = {
            point["timestamp"]: point["value"]
            for point in restored_points
        }

        buffer = self.buffers[sensor_id]
        updated_buffer = deque(maxlen=buffer.maxlen)

        for measurement in buffer:
            timestamp = measurement.measured_at.isoformat()

            if timestamp in restored_by_timestamp:
                updated_buffer.append(
                    MeasurementMessage(
                        sensor_id=measurement.sensor_external_id,
                        timestamp=measurement.measured_at,
                        value=restored_by_timestamp[timestamp],
                        value_metadata={
                            **(measurement.metadata or {}),
                            "recovered_by": "stream_worker",
                            "recovery_type": "null_value",
                        },
                    )
                )
            else:
                updated_buffer.append(measurement)

        self.buffers[sensor_id] = updated_buffer