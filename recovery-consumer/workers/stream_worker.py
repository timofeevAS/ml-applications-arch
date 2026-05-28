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
        context_size: int,
        model_name: str = "blended_daily_seasonal_profile_imputer",
        model_version: str = "latest",
    ) -> None:
        self.repo = repo
        self.ml_client = ml_client
        self.expected_step = timedelta(seconds=expected_step_seconds)
        self.context_size = context_size
        self.model_name = model_name
        self.model_version = model_version
        self.buffers: dict[str, Deque[MeasurementMessage]] = defaultdict(
            lambda: deque(maxlen=buffer_size)
        )
        self.processed_gaps: set[str] = set()
        
    def handle(self, measurement: MeasurementMessage) -> None:
        logger.debug(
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

        if current.value is None:
            logger.info(
                "Skip stream timestamp gap recovery sensor_id=%s reason=no_known_right_context start=%s end=%s",
                current.sensor_external_id,
                missing_start.isoformat(),
                missing_end.isoformat(),
            )
            return

        gap_key = (
            f"{current.sensor_external_id}:"
            f"{missing_start.isoformat()}:"
            f"{missing_end.isoformat()}:"
            f"timestamp_gap"
        )

        if gap_key in self.processed_gaps:
            logger.debug(
                "Skip already processed timestamp gap sensor_id=%s start=%s end=%s",
                current.sensor_external_id,
                missing_start.isoformat(),
                missing_end.isoformat(),
            )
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

        if not values:
            logger.info(
                "Skip stream timestamp gap recovery sensor_id=%s reason=empty_values start=%s end=%s",
                current.sensor_external_id,
                missing_start.isoformat(),
                missing_end.isoformat(),
            )
            return

        job = RecoveryJobMessage(
            job_id=(
                f"stream-timestamp-gap-"
                f"{current.sensor_external_id}-"
                f"{missing_start.isoformat()}"
            ),
            sensor_id=current.sensor_external_id,
            start_time=missing_start,
            end_time=missing_end,
            model_name=self.model_name,
            model_version=self.model_version,
        )
        logger.info(
            "Calling ML for timestamp gap sensor_id=%s job_id=%s start=%s end=%s values_count=%s first_value_time=%s last_value_time=%s",
            current.sensor_external_id,
            job.job_id,
            missing_start.isoformat(),
            missing_end.isoformat(),
            len(values),
            values[0]["timestamp"] if values else None,
            values[-1]["timestamp"] if values else None,
            )

        restored_points = self.ml_client.recover(job=job, values=values)

        self.repo.save_recovered_points(
            sensor_external_id=current.sensor_external_id,
            points=restored_points,
        )

        logger.info(
            "ML returned timestamp gap result sensor_id=%s job_id=%s restored_points_count=%s restored_points=%s",
            current.sensor_external_id,
            job.job_id,
            len(restored_points),
            restored_points,
            )

        self.processed_gaps.add(gap_key)

        logger.info(
            "Finished stream timestamp gap recovery job_id=%s restored_points=%s",
            job.job_id,
            len(restored_points),
        )

    def _find_last_closed_null_gap(
        self,
        context: list[MeasurementMessage],
    ) -> list[MeasurementMessage] | None:
        sorted_context = sorted(context, key=lambda item: item.measured_at)

        null_runs: list[list[MeasurementMessage]] = []
        current_run: list[MeasurementMessage] = []

        for item in sorted_context:
            if item.value is None:
                current_run.append(item)
                continue

            if current_run:
                null_runs.append(current_run)
                current_run = []

        # Если буфер заканчивается на None, значит справа еще нет известного значения.
        # Такой пропуск пока не закрыт, его восстанавливать рано.
        if current_run:
            return None

        if not null_runs:
            return None

        return null_runs[-1]
    
    def _build_values_with_null_gap(
        self,
        context: list[MeasurementMessage],
        null_gap: list[MeasurementMessage],
    ) -> list[dict]:
        null_start = null_gap[0].measured_at
        null_end = null_gap[-1].measured_at

        sorted_context = sorted(context, key=lambda item: item.measured_at)

        before_gap = [
            item
            for item in sorted_context
            if item.measured_at < null_start and item.value is not None
        ][-self.context_size:]

        gap_values = [
            {
                "timestamp": item.measured_at.isoformat(),
                "value": None,
                "is_recovered": False,
                "metadata": {
                    **(item.metadata or {}),
                    "gap_source": "stream_worker",
                    "gap_type": "null_value",
                },
            }
            for item in null_gap
        ]

        after_gap = [
            item
            for item in sorted_context
            if item.measured_at > null_end and item.value is not None
        ][:self.context_size]

        values = (
            self._build_values_from_context(before_gap)
            + gap_values
            + self._build_values_from_context(after_gap)
        )

        return sorted(values, key=lambda item: item["timestamp"])

    def _recover_null_values_if_needed(
        self,
        sensor_id: str,
        context: list[MeasurementMessage],
    ) -> None:
        null_gap = self._find_last_closed_null_gap(context)

        if not null_gap:
            return

        null_start = null_gap[0].measured_at
        null_end = null_gap[-1].measured_at

        sorted_context = sorted(context, key=lambda item: item.measured_at)

        before_gap = [
            item
            for item in sorted_context
            if item.measured_at < null_start and item.value is not None
        ][-self.context_size:]

        after_gap = [
            item
            for item in sorted_context
            if item.measured_at > null_end and item.value is not None
        ][:self.context_size]

        if not before_gap or not after_gap:
            logger.info(
                "Skip null value recovery sensor_id=%s reason=not_enough_context start=%s end=%s before_points=%s after_points=%s",
                sensor_id,
                null_start.isoformat(),
                null_end.isoformat(),
                len(before_gap),
                len(after_gap),
            )
            return

        gap_key = (
            f"{sensor_id}:"
            f"{null_start.isoformat()}:"
            f"{null_end.isoformat()}:"
            f"null_value"
        )

        if gap_key in self.processed_gaps:
            logger.debug(
                "Skip already processed null gap sensor_id=%s start=%s end=%s",
                sensor_id,
                null_start.isoformat(),
                null_end.isoformat(),
            )
            return

        logger.info(
            "Detected stream null value gap sensor_id=%s start=%s end=%s null_points=%s before_points=%s after_points=%s",
            sensor_id,
            null_start.isoformat(),
            null_end.isoformat(),
            len(null_gap),
            len(before_gap),
            len(after_gap),
        )

        values = self._build_values_with_null_gap(
            context=context,
            null_gap=null_gap,
        )

        job = RecoveryJobMessage(
            job_id=f"stream-null-gap-{sensor_id}-{null_start.isoformat()}",
            sensor_id=sensor_id,
            start_time=null_start,
            end_time=null_end,
            model_name=self.model_name,
            model_version=self.model_version,
        )

        logger.info(
            "Calling ML for null gap sensor_id=%s job_id=%s start=%s end=%s values_count=%s first_value_time=%s last_value_time=%s",
            sensor_id,
            job.job_id,
            null_start.isoformat(),
            null_end.isoformat(),
            len(values),
            values[0]["timestamp"] if values else None,
            values[-1]["timestamp"] if values else None,
            
            )
        restored_points = self.ml_client.recover(job=job, values=values)

        logger.info(
            "ML returned null gap result sensor_id=%s job_id=%s restored_points_count=%s restored_points=%s",
            sensor_id,
            job.job_id,
            len(restored_points),
            restored_points,
            )

        null_timestamps = {
            item.measured_at.isoformat()
            for item in null_gap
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

        self.processed_gaps.add(gap_key)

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
        before_gap = [
            item
            for item in context
            if item.measured_at < missing_start and item.value is not None
        ][-self.context_size:]

        values = self._build_values_from_context(before_gap)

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

        if current.value is not None:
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