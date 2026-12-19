from __future__ import annotations

import logging

import psycopg
from pydantic import ValidationError

from core.consumer import build_consumer, handle_message, iter_messages
from core.repo import MeasurementsRepo
from core.settings import settings


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main() -> None:
    logger.info("Starting recovery consumer application")
    consumer = build_consumer()
    logger.info(
        "Started Kafka consumer topic=%s group_id=%s bootstrap_servers=%s",
        settings.kafka_topic,
        settings.kafka_group_id,
        settings.kafka_bootstrap_servers,
    )

    try:
        logger.info("Connecting to TimescaleDB")
        with psycopg.connect(settings.db_dsn) as conn:
            logger.info("Connected to TimescaleDB")
            repo = MeasurementsRepo(conn)

            for message in iter_messages(consumer, conn):
                logger.info(
                    "Received Kafka message topic=%s partition=%s offset=%s key=%s payload_size=%s",
                    message.topic,
                    message.partition,
                    message.offset,
                    message.key,
                    len(message.value),
                )
                try:
                    handle_message(repo, message.value)
                except (ValueError, ValidationError) as exc:
                    logger.warning(
                        "Skipping invalid Kafka message topic=%s partition=%s offset=%s error=%s",
                        message.topic,
                        message.partition,
                        message.offset,
                        exc,
                    )
                    consumer.commit()
                    logger.info(
                        "Committed skipped Kafka message topic=%s partition=%s offset=%s",
                        message.topic,
                        message.partition,
                        message.offset,
                    )
                    continue
                except Exception:
                    logger.exception(
                        "Failed to save Kafka message topic=%s partition=%s offset=%s. Offset is not committed.",
                        message.topic,
                        message.partition,
                        message.offset,
                    )
                    continue

                consumer.commit()
                logger.info(
                    "Committed Kafka message topic=%s partition=%s offset=%s",
                    message.topic,
                    message.partition,
                    message.offset,
                )
    finally:
        logger.info("Closing Kafka consumer")
        consumer.close()
        logger.info("Kafka consumer closed")


if __name__ == "__main__":
    main()
