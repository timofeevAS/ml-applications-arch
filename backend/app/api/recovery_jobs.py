import os
import shutil
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from psycopg import Connection

from app.database import get_connection
from app.schemas.recovery_jobs import RecoveryJobResponse

router = APIRouter()

RECOVERY_JOBS_INPUT_DIR = Path(
    os.getenv("RECOVERY_JOBS_INPUT_DIR", "../storage/recovery_jobs/input")
)


@router.post(
    "/recovery-jobs",
    response_model=RecoveryJobResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_recovery_job(
    sensor_id: int = Form(...),
    file: UploadFile = File(...),
    connection: Connection = Depends(get_connection),
) -> RecoveryJobResponse:
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a filename.",
        )

    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only CSV files are supported.",
        )

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id
            FROM sensors
            WHERE id = %s;
            """,
            [sensor_id],
        )
        sensor = cursor.fetchone()

        if sensor is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Sensor with id={sensor_id} was not found.",
            )

        cursor.execute(
            """
            SELECT id
            FROM batch_job_status
            WHERE status = 'created';
            """
        )
        created_status = cursor.fetchone()

        if created_status is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Batch job status 'created' is not configured.",
            )

        RECOVERY_JOBS_INPUT_DIR.mkdir(parents=True, exist_ok=True)

        safe_filename = Path(file.filename).name
        saved_filename = f"{uuid4()}_{safe_filename}"
        saved_path = RECOVERY_JOBS_INPUT_DIR / saved_filename

        with saved_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        input_file = saved_path.as_posix()

        cursor.execute(
            """
            INSERT INTO batch_jobs (
                status_id,
                input_file,
                result_file,
                started_at,
                finished_at,
                created_at,
                sensor_id
            )
            VALUES (%s, %s, NULL, NULL, NULL, now(), %s)
            RETURNING id, input_file, result_file, sensor_id;
            """,
            [created_status["id"], input_file, sensor_id],
        )
        created_job = cursor.fetchone()

    connection.commit()

    return RecoveryJobResponse(
        job_id=created_job["id"],
        sensor_id=created_job["sensor_id"],
        status="created",
        input_file=created_job["input_file"],
        result_file=created_job["result_file"],
    )
