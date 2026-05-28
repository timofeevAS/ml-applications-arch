import json
from dataclasses import asdict
from typing import Any # noqa: F401

from kafka import KafkaProducer

from publisher.base import Publisher
from transformers.base import Measurment


class KafkaPublisher(Publisher):
    def __init__(
        self,
        bootstrap_servers: str | list[str] = "localhost:9092",
        topic: str = "measurements",
    ) -> None:
        self.topic = topic

        self.producer = KafkaProducer(
            bootstrap_servers=bootstrap_servers,
            key_serializer=self.__key_serializer,
            value_serializer=self.__value_serializer,
            acks="all",
            retries=3,
            linger_ms=10,
        )

    def publish(self, data: list[Measurment]) -> None:
        for item in data:
            value = asdict(item)

            self.producer.send(
                topic=self.topic,
                key=item.sensor_id,
                value=value,
            )

        self.producer.flush()

    def close(self) -> None:
        self.producer.close()

    @staticmethod
    def __key_serializer(key: Any) -> bytes:
        return str(key).encode("utf-8")

    @staticmethod
    def __value_serializer(value: Any) -> bytes:
        return json.dumps(
            value,
            default=str,
            ensure_ascii=False,
        ).encode("utf-8")
