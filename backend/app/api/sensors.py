from datetime import datetime

from fastapi import APIRouter, Depends, Query
from psycopg import Connection

from app.database import get_connection
from app.schemas.sensors import (
    SensorReadingResponse,
    SensorResponse,
    SensorSummaryResponse,
)

router = APIRouter()


@router.get("/sensors", response_model=list[SensorResponse])
def get_sensors(
    connection: Connection = Depends(get_connection),
) -> list[SensorResponse]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, name, source, unit
            FROM sensors
            ORDER BY id;
            """
        )
        sensors = cursor.fetchall()

    return [SensorResponse(**sensor) for sensor in sensors]

@router.get("/sensors/{sensor_id}/readings", response_model=list[SensorReadingResponse])
def get_sensor_readings(
    sensor_id: int,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=10_000),
    connection: Connection = Depends(get_connection),
) -> list[SensorReadingResponse]:
    query = """
        SELECT
            measured_at AS timestamp,
            value,
            is_recovered,
            metadata
        FROM measurements_history
        WHERE sensor_id = %s
    """
    params: list[object] = [sensor_id]

    if from_ is not None:
        query += " AND measured_at >= %s"
        params.append(from_)

    if to is not None:
        query += " AND measured_at <= %s"
        params.append(to)

    query += " ORDER BY measured_at LIMIT %s"
    params.append(limit)

    with connection.cursor() as cursor:
        cursor.execute(query, params)
        readings = cursor.fetchall()

    return [SensorReadingResponse(**reading) for reading in readings]

@router.get("/sensors/{sensor_id}/summary", response_model=SensorSummaryResponse)
def get_sensor_summary(
    sensor_id: int,
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    connection: Connection = Depends(get_connection),
) -> SensorSummaryResponse:
    query = """
        SELECT
            COUNT(*) AS points_count,
            COUNT(*) FILTER (WHERE value IS NULL) AS missing_count,
            COUNT(*) FILTER (WHERE is_recovered = true) AS recovered_count,
            COUNT(*) FILTER (WHERE value IS NULL AND is_recovered = false) AS not_recovered_count
        FROM measurements_history
        WHERE sensor_id = %s
    """
    params: list[object] = [sensor_id]

    if from_ is not None:
        query += " AND measured_at >= %s"
        params.append(from_)

    if to is not None:
        query += " AND measured_at <= %s"
        params.append(to)

    with connection.cursor() as cursor:
        cursor.execute(query, params)
        summary = cursor.fetchone()

    return SensorSummaryResponse(sensor_id=sensor_id, **summary)
