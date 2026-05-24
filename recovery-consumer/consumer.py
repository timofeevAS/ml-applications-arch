from __future__ import annotations

import logging

from kafka import KafkaConsumer

from models import MeasurementMessage
from repo import MeasurementsRepo
from settings import settings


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
        auto_offset_reset="earliest",
    )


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
