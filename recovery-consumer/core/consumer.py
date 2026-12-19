from __future__ import annotations

import logging
import os
from pathlib import Path

from kafka import KafkaConsumer

from core.models import MeasurementMessage
from core.repo import MeasurementsRepo
from core.settings import settings


logger = logging.getLogger(__name__)


def build_consumer() -> KafkaConsumer:
    logger.info(
        "Building Kafka consumer topic=%s bootstrap_servers=%s group_id=%s",
        settings.kafka_topic,
        settings.kafka_bootstrap_servers,
        settings.kafka_group_id,
    )

    return KafkaConsumer(
        settings.kafka_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.kafka_group_id,
        enable_auto_commit=False,
        consumer_timeout_ms=3000,
        auto_offset_reset="earliest",
    )


def build_recovery_consumer() -> KafkaConsumer:
    logger.info(
        "Building Kafka batch recovery consumer topic=%s bootstrap_servers=%s group_id=%s",
        settings.recovery_kafka_topic,
        settings.kafka_bootstrap_servers,
        settings.recovery_kafka_group_id,
    )

    return KafkaConsumer(
        settings.recovery_kafka_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.recovery_kafka_group_id,
        enable_auto_commit=False,
        consumer_timeout_ms=3000,
        auto_offset_reset="earliest",
    )


def iter_messages(consumer: KafkaConsumer, conn):
    """Keep the loop observable even when the assigned topic is idle."""
    heartbeat = os.getenv("HEARTBEAT_PATH")
    while True:
        message = next(consumer, None)
        if message is not None:
            yield message
        elif heartbeat:
            with conn.transaction():
                conn.execute("SELECT 1")
        if heartbeat and consumer.assignment():
            Path(heartbeat).touch()


def handle_message(repo: MeasurementsRepo, raw_value: bytes) -> None:
    logger.info("Parsing Kafka message payload_size=%s bytes", len(raw_value))

    measurement = MeasurementMessage.from_json(raw_value)

    logger.info(
        "Parsed measurement sensor_id=%s measured_at=%s value=%s",
        measurement.sensor_external_id,
        measurement.measured_at.isoformat(),
        measurement.value,
    )

    repo.save(measurement)

