from __future__ import annotations

import csv
import logging
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from core.ml_client import MLInferenceClient
from core.models import BatchRecoveryJobMessage, RecoveryJobMessage
from core.repo import MeasurementsRepo

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONSUMER_ROOT = Path(__file__).resolve().parents[1]
RECOVERY_JOBS_OUTPUT_DIR = Path(
    os.getenv("RECOVERY_JOBS_OUTPUT_DIR", "../storage/recovery_jobs/output")
)
TIMESTAMP_COLUMNS = ("measured_time", "timestamp", "measured_at")
VALUE_COLUMNS = ("vehicle_count_last_hour", "value")


class BatchRecoveryWorker:
    def __init__(self, repo: MeasurementsRepo, ml_client: MLInferenceClient) -> None:
        self.repo = repo
        self.ml_client = ml_client

    def handle(self, job: BatchRecoveryJobMessage) -> None:
        logger.info(
            "Started batch recovery job job_id=%s sensor_id=%s input_file=%s",
            job.job_id,
            job.sensor_id,
            job.input_file,
        )

        try:
            self.repo.mark_batch_job_progress(job.job_id)
            values, timestamp_column, value_column = self._read_input_csv(job.input_file)

            if not values:
                raise ValueError(f"Input file has no data rows: {job.input_file}")

            start_time = min(point["parsed_timestamp"] for point in values)
            end_time = max(point["parsed_timestamp"] for point in values)

            if end_time <= start_time:
                end_time = start_time + timedelta(seconds=1)

            interval_job = RecoveryJobMessage(
                job_id=str(job.job_id),
                sensor_id=str(job.sensor_id),
                start_time=start_time,
                end_time=end_time,
                model_name=job.model_name,
                model_version=job.model_version,
            )
            ml_values = [
                {
                    "timestamp": point["parsed_timestamp"].isoformat(),
                    "value": point["value"],
                    "is_recovered": False,
                    "metadata": point["metadata"],
                }
                for point in values
            ]

            restored_points = self.ml_client.recover(
                job=interval_job,
                values=ml_values,
            )

            result_file = self._write_result_csv(
                job=job,
                values=values,
                restored_points=restored_points,
                timestamp_column=timestamp_column,
                value_column=value_column,
            )
            self.repo.mark_batch_job_done(job.job_id, result_file.as_posix())

            logger.info(
                "Finished batch recovery job job_id=%s restored_points=%s result_file=%s",
                job.job_id,
                len(restored_points),
                result_file.as_posix(),
            )

        except Exception:
            logger.exception("Failed batch recovery job job_id=%s", job.job_id)
            self.repo.mark_batch_job_error(job.job_id)

    def _read_input_csv(
        self,
        input_file: str,
    ) -> tuple[list[dict[str, Any]], str, str]:
        input_path = self._resolve_path(Path(input_file))

        with input_path.open("r", encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)

            if reader.fieldnames is None:
                raise ValueError(f"Input CSV has no header: {input_path}")

            timestamp_column = self._find_column(reader.fieldnames, TIMESTAMP_COLUMNS)
            value_column = self._find_column(reader.fieldnames, VALUE_COLUMNS)
            values: list[dict[str, Any]] = []

            for row in reader:
                timestamp_raw = row.get(timestamp_column)

                if timestamp_raw is None or timestamp_raw == "":
                    continue

                value_raw = row.get(value_column)
                parsed_timestamp = self._parse_timestamp(timestamp_raw)

                values.append(
                    {
                        "row": row,
                        "parsed_timestamp": parsed_timestamp,
                        "value": self._parse_value(value_raw),
                        "metadata": {
                            "source": "batch_recovery_csv",
                            "input_file": input_path.as_posix(),
                        },
                    }
                )

        return values, timestamp_column, value_column

    def _write_result_csv(
        self,
        job: BatchRecoveryJobMessage,
        values: list[dict[str, Any]],
        restored_points: list[dict[str, Any]],
        timestamp_column: str,
        value_column: str,
    ) -> Path:
        output_dir = self._resolve_output_dir(RECOVERY_JOBS_OUTPUT_DIR)
        output_dir.mkdir(parents=True, exist_ok=True)

        result_file = output_dir / f"recovery_job_{job.job_id}_result.csv"
        restored_by_timestamp = {
            self._parse_timestamp(str(point["timestamp"])).isoformat(): point
            for point in restored_points
        }

        fieldnames = list(values[0]["row"].keys())

        if "is_recovered" not in fieldnames:
            fieldnames.append("is_recovered")

        with result_file.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()

            for value in values:
                row = dict(value["row"])
                timestamp = value["parsed_timestamp"].isoformat()
                restored_point = restored_by_timestamp.get(timestamp)

                if restored_point is not None and (value["value"] is None):
                    row[value_column] = restored_point["value"]
                    row["is_recovered"] = "true"
                else:
                    row["is_recovered"] = "false"

                writer.writerow(row)

        return result_file

    def _resolve_path(self, path: Path) -> Path:
        if path.is_absolute() and path.exists():
            return path

        candidates = [
            path,
            Path.cwd() / path,
            CONSUMER_ROOT / path,
            PROJECT_ROOT / path,
        ]

        for candidate in candidates:
            if candidate.exists():
                return candidate.resolve()

        raise FileNotFoundError(f"File not found: {path}")

    def _resolve_output_dir(self, path: Path) -> Path:
        if path.is_absolute():
            return path

        return (CONSUMER_ROOT / path).resolve()

    @staticmethod
    def _find_column(fieldnames: list[str], candidates: tuple[str, ...]) -> str:
        for candidate in candidates:
            if candidate in fieldnames:
                return candidate

        raise ValueError(
            f"CSV must contain one of columns {', '.join(candidates)}."
        )

    @staticmethod
    def _parse_timestamp(value: str):
        from datetime import datetime

        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    @staticmethod
    def _parse_value(value: str | None) -> float | None:
        if value is None or value == "":
            return None

        return float(value)
