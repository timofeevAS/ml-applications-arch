from __future__ import annotations

import logging

from psycopg import Connection
from psycopg.types.json import Jsonb

from core.models import MeasurementMessage, SensorIdentity


logger = logging.getLogger(__name__)


class MeasurementsRepo:
    def __init__(self, conn: Connection) -> None:
        self.conn = conn

    def mark_batch_job_progress(self, job_id: int) -> None:
        self._update_batch_job_status(
            job_id=job_id,
            status="progress",
            set_started_at=True,
        )

    def mark_batch_job_done(self, job_id: int, result_file: str) -> None:
        self._update_batch_job_status(
            job_id=job_id,
            status="done",
            result_file=result_file,
            set_finished_at=True,
        )

    def mark_batch_job_error(self, job_id: int) -> None:
        self._update_batch_job_status(
            job_id=job_id,
            status="error",
            set_finished_at=True,
        )

    def _update_batch_job_status(
        self,
        job_id: int,
        status: str,
        result_file: str | None = None,
        set_started_at: bool = False,
        set_finished_at: bool = False,
    ) -> None:
        assignments = ["status_id = batch_job_status.id"]
        params: list[object] = []

        if result_file is not None:
            assignments.append("result_file = %s")
            params.append(result_file)

        if set_started_at:
            assignments.append("started_at = COALESCE(started_at, now())")

        if set_finished_at:
            assignments.append("finished_at = now()")

        params.extend([job_id, status])

        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.execute(
                    f"""
                    UPDATE batch_jobs
                    SET {", ".join(assignments)}
                    FROM batch_job_status
                    WHERE batch_jobs.id = %s
                      AND batch_job_status.status = %s;
                    """,
                    params,
                )

                # psycopg rowcount is reliable for UPDATE here; keep this explicit
                # because a missing status row would otherwise be easy to miss.
                if cur.rowcount == 0:
                    raise RuntimeError(
                        f"Failed to update batch job id={job_id} to status={status}."
                    )

    def save(self, measurement: MeasurementMessage) -> None:
        logger.info(
            "Saving measurement sensor_id=%s measured_at=%s",
            measurement.sensor_external_id,
            measurement.measured_at.isoformat(),
        )
        with self.conn.transaction():
            sensor_id = self.get_or_create_sensor(measurement.sensor)
            self.upsert_measurement(sensor_id, measurement)
        logger.info(
            "Saved measurement sensor_id=%s sensor_db_id=%s measured_at=%s",
            measurement.sensor_external_id,
            sensor_id,
            measurement.measured_at.isoformat(),
        )

    def get_or_create_sensor(self, sensor: SensorIdentity) -> int:
        logger.info(
            "Looking up sensor source=%s name=%s unit=%s",
            sensor.source,
            sensor.name,
            sensor.unit,
        )
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM sensors
                WHERE source = %s AND name = %s;
                """,
                (sensor.source, sensor.name),
            )
            row = cur.fetchone()
            if row is not None:
                sensor_id = int(row[0])
                logger.info("Found existing sensor id=%s source=%s name=%s", sensor_id, sensor.source, sensor.name)
                return sensor_id

            cur.execute(
                """
                INSERT INTO sensors (source, name, unit, created_at)
                VALUES (%s, %s, %s, now())
                RETURNING id;
                """,
                (sensor.source, sensor.name, sensor.unit),
            )
            created = cur.fetchone()
            if created is None:
                raise RuntimeError("Failed to create sensor.")

            sensor_id = int(created[0])
            logger.info("Created sensor id=%s source=%s name=%s", sensor_id, sensor.source, sensor.name)
            return sensor_id

    def upsert_measurement(self, sensor_id: int, measurement: MeasurementMessage) -> None:
        logger.info(
            "Upserting measurement sensor_db_id=%s measured_at=%s",
            sensor_id,
            measurement.measured_at.isoformat(),
        )
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM measurements
                WHERE sensor_id = %s AND measured_at = %s;
                """,
                (sensor_id, measurement.measured_at),
            )
            row = cur.fetchone()

            if row is not None:
                measurement_id = int(row[0])
                cur.execute(
                    """
                    UPDATE measurements
                    SET value = %s,
                        metadata = %s
                    WHERE id = %s;
                    """,
                    (measurement.value, Jsonb(measurement.metadata), measurement_id),
                )
                logger.info(
                    "Updated measurement id=%s sensor_db_id=%s measured_at=%s",
                    measurement_id,
                    sensor_id,
                    measurement.measured_at.isoformat(),
                )
                return

            cur.execute(
                """
                INSERT INTO measurements (
                    measured_at,
                    value,
                    is_recovered,
                    metadata,
                    created_at,
                    sensor_id
                )
                VALUES (%s, %s, false, %s, now(), %s);
                """,
                (
                    measurement.measured_at,
                    measurement.value,
                    Jsonb(measurement.metadata),
                    sensor_id,
                ),
            )
            logger.info(
                "Inserted measurement sensor_db_id=%s measured_at=%s",
                sensor_id,
                measurement.measured_at.isoformat(),
            )

    def get_measurements_for_recovery(
        self,
        sensor_external_id: str,
        start_time,
        end_time,
    ) -> list[dict]:
        sensor = MeasurementMessage(
            sensor_id=sensor_external_id,
            timestamp=start_time,
            value=None,
            value_metadata={},
        ).sensor

        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT m.measured_at, m.value, m.is_recovered, m.metadata
                FROM measurements m
                JOIN sensors s ON s.id = m.sensor_id
                WHERE s.source = %s
                AND s.name = %s
                AND m.measured_at BETWEEN %s AND %s
                ORDER BY m.measured_at;
                """,
                (sensor.source, sensor.name, start_time, end_time),
            )

            return [
                {
                    "timestamp": row[0].isoformat(),
                    "value": row[1],
                    "is_recovered": row[2],
                    "metadata": row[3],
                }
                for row in cur.fetchall()
            ]
        
    def save_recovered_points(
        self,
        sensor_external_id: str,
        points: list[dict],
    ) -> None:
        """
        Сохраняет восстановленные точки в тот же sensor_id,
        к которому относятся исходные измерения.

        Если timestamp уже есть в measurements — обновляем строку.
        Если timestamp отсутствовал — вставляем новую строку.
        """

        if not points:
            return

        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id
                    FROM sensors
                    WHERE name = %s
                    LIMIT 1;
                    """,
                    (sensor_external_id,),
                )

                sensor_row = cur.fetchone()

                if sensor_row is None:
                    raise RuntimeError(
                        f"Sensor not found for recovered points: {sensor_external_id}"
                    )

                sensor_id = int(sensor_row[0])

                for point in points:
                    point_metadata = point.get("metadata", {}) or {}

                    cur.execute(
                        """
                        SELECT id
                        FROM measurements
                        WHERE sensor_id = %s
                          AND measured_at = %s;
                        """,
                        (
                            sensor_id,
                            point["timestamp"],
                        ),
                    )

                    row = cur.fetchone()

                    if row is not None:
                        measurement_id = int(row[0])

                        cur.execute(
                            """
                            UPDATE measurements
                            SET value = %s,
                                is_recovered = true,
                                metadata = COALESCE(metadata, '{}'::jsonb) || %s
                            WHERE id = %s;
                            """,
                            (
                                point["value"],
                                Jsonb(point_metadata),
                                measurement_id,
                            ),
                        )

                        logger.info(
                            "Updated recovered measurement id=%s sensor_db_id=%s measured_at=%s",
                            measurement_id,
                            sensor_id,
                            point["timestamp"],
                        )

                        continue

                    cur.execute(
                        """
                        INSERT INTO measurements (
                            measured_at,
                            value,
                            is_recovered,
                            metadata,
                            created_at,
                            sensor_id
                        )
                        VALUES (%s, %s, true, %s, now(), %s);
                        """,
                        (
                            point["timestamp"],
                            point["value"],
                            Jsonb(point_metadata),
                            sensor_id,
                        ),
                    )

                    logger.info(
                        "Inserted recovered measurement sensor_db_id=%s measured_at=%s",
                        sensor_id,
                        point["timestamp"],
                    )

    def get_recent_measurements_for_stream_recovery(
        self,
        limit_per_sensor: int,
        include_recovered: bool = False,
    ) -> list[MeasurementMessage]:
        """
        Возвращает последние N измерений для каждого датчика.
        """

        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    source,
                    name,
                    unit,
                    measured_at,
                    value,
                    metadata
                FROM (
                    SELECT
                        s.source,
                        s.name,
                        s.unit,
                        m.measured_at,
                        m.value,
                        m.metadata,
                        m.is_recovered,
                        row_number() OVER (
                            PARTITION BY m.sensor_id
                            ORDER BY m.measured_at DESC
                        ) AS rn
                    FROM measurements m
                    JOIN sensors s ON s.id = m.sensor_id
                    WHERE (%s = true OR m.is_recovered = false)
                ) t
                WHERE rn <= %s
                ORDER BY source, name, measured_at;
                """,
                (include_recovered, limit_per_sensor),
            )

            rows = cur.fetchall()

        measurements: list[MeasurementMessage] = []

        for source, name, unit, measured_at, value, metadata in rows:
            sensor_external_id = name

            measurements.append(
                MeasurementMessage(
                    sensor_id=sensor_external_id,
                    timestamp=measured_at,
                    value=value,
                    value_metadata=metadata or {},
                )
            )

        return measurements
