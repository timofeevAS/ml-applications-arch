from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import psycopg

from core.ml_client import MLInferenceClient
from core.repo import MeasurementsRepo
from core.settings import settings
from workers.stream_worker import StreamRecoveryWorker


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


def main() -> None:
    logger.info("Starting stream recovery worker application")
    logger.info("Connecting to TimescaleDB")

    with psycopg.connect(settings.db_dsn) as conn:
        logger.info("Connected to TimescaleDB")

        repo = MeasurementsRepo(conn)
        ml_client = MLInferenceClient()

        worker = StreamRecoveryWorker(
            repo=repo,
            ml_client=ml_client,
            expected_step_seconds=settings.stream_expected_step_seconds,
            buffer_size=settings.stream_buffer_size,
            context_size=settings.stream_context_size,
        )

        heartbeat = os.getenv("HEARTBEAT_PATH")
        while True:
            logger.info("Reading recent measurements from DB")

            measurements = repo.get_recent_measurements_for_stream_recovery(
                limit_per_sensor=settings.stream_buffer_size,
            )

            logger.info(
                "Loaded measurements from DB count=%s",
                len(measurements),
            )

            for measurement in measurements:
                worker.handle(measurement)

            conn.commit()
            if heartbeat:
                Path(heartbeat).touch()

            logger.info("Stream recovery iteration finished")

            time.sleep(settings.stream_poll_interval_seconds)


if __name__ == "__main__":
    main()