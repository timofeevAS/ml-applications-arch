from __future__ import annotations

import logging

import psycopg
from pydantic import ValidationError

from core.consumer import build_recovery_consumer, iter_messages
from core.ml_client import MLInferenceClient
from core.models import BatchRecoveryJobMessage
from core.repo import MeasurementsRepo
from core.settings import settings
from workers.batch_worker import BatchRecoveryWorker


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main() -> None:
    logger.info("Starting batch recovery worker application")

    consumer = build_recovery_consumer()
    logger.info(
        "Started Kafka batch recovery consumer topic=%s group_id=%s bootstrap_servers=%s",
        settings.recovery_kafka_topic,
        settings.recovery_kafka_group_id,
        settings.kafka_bootstrap_servers,
    )

    try:
        logger.info("Connecting to TimescaleDB")

        with psycopg.connect(settings.db_dsn) as conn:
            logger.info("Connected to TimescaleDB")

            repo = MeasurementsRepo(conn)
            ml_client = MLInferenceClient()
            worker = BatchRecoveryWorker(repo=repo, ml_client=ml_client)

            for message in iter_messages(consumer, conn):
                logger.info(
                    "Received batch recovery job message topic=%s partition=%s offset=%s key=%s payload_size=%s",
                    message.topic,
                    message.partition,
                    message.offset,
                    message.key,
                    len(message.value),
                )

                try:
                    logger.info(
                        "Parsing batch recovery job payload_size=%s bytes",
                        len(message.value),
                    )
                    job = BatchRecoveryJobMessage.from_json(message.value)
                    logger.info(
                        "Parsed batch recovery job job_id=%s sensor_id=%s",
                        job.job_id,
                        job.sensor_id,
                    )
                    worker.handle(job)

                except (ValueError, ValidationError) as exc:
                    logger.warning(
                        "Skipping invalid batch recovery job message topic=%s partition=%s offset=%s error=%s",
                        message.topic,
                        message.partition,
                        message.offset,
                        exc,
                    )
                    consumer.commit()
                    logger.info(
                        "Committed skipped batch recovery job message topic=%s partition=%s offset=%s",
                        message.topic,
                        message.partition,
                        message.offset,
                    )
                    continue

                except Exception:
                    logger.exception(
                        "Failed to process batch recovery job message topic=%s partition=%s offset=%s. Offset is not committed.",
                        message.topic,
                        message.partition,
                        message.offset,
                    )
                    continue

                consumer.commit()
                logger.info(
                    "Committed batch recovery job message topic=%s partition=%s offset=%s",
                    message.topic,
                    message.partition,
                    message.offset,
                )

    finally:
        logger.info("Closing Kafka batch recovery consumer")
        consumer.close()
        logger.info("Kafka batch recovery consumer closed")


if __name__ == "__main__":
    main()
