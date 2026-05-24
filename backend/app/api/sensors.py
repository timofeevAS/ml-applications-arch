from fastapi import APIRouter, Depends
from psycopg import Connection

from app.database import get_connection
from app.schemas.sensors import SensorResponse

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
