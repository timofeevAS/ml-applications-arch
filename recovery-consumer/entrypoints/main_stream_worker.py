from __future__ import annotations

import logging

import psycopg
from pydantic import ValidationError

from core.consumer import build_consumer
from core.ml_client import MLInferenceClient
from core.models import MeasurementMessage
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

    consumer = build_consumer()

    logger.info(
        "Started Kafka stream consumer topic=%s group_id=%s bootstrap_servers=%s",
        settings.kafka_topic,
        settings.kafka_group_id,
        settings.kafka_bootstrap_servers,
    )

    try:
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
            )

            for message in consumer:
                logger.info(
                    "Received stream measurement topic=%s partition=%s offset=%s key=%s payload_size=%s",
                    message.topic,
                    message.partition,
                    message.offset,
                    message.key,
                    len(message.value),
                )

                try:
                    measurement = MeasurementMessage.from_json(message.value)
                    worker.handle(measurement)

                except (ValueError, ValidationError) as exc:
                    logger.warning(
                        "Skipping invalid stream measurement topic=%s partition=%s offset=%s error=%s",
                        message.topic,
                        message.partition,
                        message.offset,
                        exc,
                    )
                    consumer.commit()
                    continue

                except Exception:
                    logger.exception(
                        "Failed to process stream measurement topic=%s partition=%s offset=%s. Offset is not committed.",
                        message.topic,
                        message.partition,
                        message.offset,
                    )
                    continue

                consumer.commit()

                logger.info(
                    "Committed stream measurement topic=%s partition=%s offset=%s",
                    message.topic,
                    message.partition,
                    message.offset,
                )

    finally:
        logger.info("Closing Kafka stream consumer")
        consumer.close()
        logger.info("Kafka stream consumer closed")


if __name__ == "__main__":
    main()