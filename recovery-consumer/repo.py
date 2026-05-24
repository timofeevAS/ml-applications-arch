from __future__ import annotations

import logging

from psycopg import Connection
from psycopg.types.json import Jsonb

from models import MeasurementMessage, SensorIdentity


logger = logging.getLogger(__name__)


class MeasurementsRepo:
    def __init__(self, conn: Connection) -> None:
        self.conn = conn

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
