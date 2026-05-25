import json
import os
from typing import Any


KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
RECOVERY_JOBS_TOPIC = os.getenv("RECOVERY_KAFKA_TOPIC", "recovery-jobs")


def publish_recovery_job(job: dict[str, Any]) -> None:
    from kafka import KafkaProducer

    producer = KafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
        key_serializer=_serialize_key,
        value_serializer=_serialize_value,
        acks="all",
        retries=3,
        linger_ms=10,
    )

    try:
        producer.send(
            topic=RECOVERY_JOBS_TOPIC,
            key=job["job_id"],
            value=job,
        )
        producer.flush()
    finally:
        producer.close()


def _serialize_key(key: Any) -> bytes:
    return str(key).encode("utf-8")


def _serialize_value(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")
