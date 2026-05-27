import logging
import os
import shutil
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from psycopg import Connection

from app.database import get_connection
from app.kafka import KAFKA_BOOTSTRAP_SERVERS, RECOVERY_JOBS_TOPIC, publish_recovery_job
from app.schemas.recovery_jobs import RecoveryJobResponse

router = APIRouter()
logger = logging.getLogger(__name__)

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

    kafka_message = {
        "job_id": created_job["id"],
        "sensor_id": created_job["sensor_id"],
        "input_file": created_job["input_file"],
    }

    try:
        publish_recovery_job(kafka_message)
    except Exception as exc:
        logger.exception(
            "Failed to publish recovery job to Kafka topic=%s bootstrap_servers=%s job_id=%s",
            RECOVERY_JOBS_TOPIC,
            KAFKA_BOOTSTRAP_SERVERS,
            created_job["id"],
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "message": "Recovery job was created, but Kafka message was not published.",
                "kafka_topic": RECOVERY_JOBS_TOPIC,
                "kafka_bootstrap_servers": KAFKA_BOOTSTRAP_SERVERS,
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        ) from exc

    return RecoveryJobResponse(
        job_id=created_job["id"],
        sensor_id=created_job["sensor_id"],
        status="created",
        input_file=created_job["input_file"],
        result_file=created_job["result_file"],
    )


@router.get("/recovery-jobs", response_model=list[RecoveryJobResponse])
def get_recovery_jobs(
    sensor_id: int | None = Query(default=None),
    job_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=1000),
    connection: Connection = Depends(get_connection),
) -> list[RecoveryJobResponse]:
    query = """
        SELECT
            batch_jobs.id AS job_id,
            batch_jobs.sensor_id,
            batch_job_status.status,
            batch_jobs.input_file,
            batch_jobs.result_file
        FROM batch_jobs
        JOIN batch_job_status
            ON batch_jobs.status_id = batch_job_status.id
        WHERE TRUE
    """
    params: list[object] = []

    if sensor_id is not None:
        query += " AND batch_jobs.sensor_id = %s"
        params.append(sensor_id)

    if job_status is not None:
        query += " AND batch_job_status.status = %s"
        params.append(job_status)

    query += " ORDER BY batch_jobs.created_at DESC LIMIT %s"
    params.append(limit)

    with connection.cursor() as cursor:
        cursor.execute(query, params)
        jobs = cursor.fetchall()

    return [RecoveryJobResponse(**job) for job in jobs]

@router.get("/recovery-jobs/{job_id}", response_model=RecoveryJobResponse)
def get_recovery_job(
    job_id: int,
    connection: Connection = Depends(get_connection),
) -> RecoveryJobResponse:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                batch_jobs.id AS job_id,
                batch_jobs.sensor_id,
                batch_job_status.status,
                batch_jobs.input_file,
                batch_jobs.result_file
            FROM batch_jobs
            JOIN batch_job_status
                ON batch_jobs.status_id = batch_job_status.id
            WHERE batch_jobs.id = %s;
            """,
            [job_id],
        )
        job = cursor.fetchone()

    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recovery job with id={job_id} was not found.",
        )

    return RecoveryJobResponse(**job)

@router.get("/recovery-jobs/{job_id}/result")
def download_recovery_job_result(
    job_id: int,
    connection: Connection = Depends(get_connection),
) -> FileResponse:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                batch_jobs.result_file,
                batch_job_status.status
            FROM batch_jobs
            JOIN batch_job_status
                ON batch_jobs.status_id = batch_job_status.id
            WHERE batch_jobs.id = %s;
            """,
            [job_id],
        )
        job = cursor.fetchone()

    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recovery job with id={job_id} was not found.",
        )

    if job["status"] != "done":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Recovery job result is not ready yet.",
        )

    if job["result_file"] is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery job result file was not found.",
        )

    result_path = Path(job["result_file"])

    if not result_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery job result file does not exist on disk.",
        )

    return FileResponse(
        path=result_path,
        media_type="text/csv",
        filename=result_path.name,
    )
