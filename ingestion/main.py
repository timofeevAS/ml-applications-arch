import os
import time
from datetime import datetime
from pathlib import Path

from deduplicator import InMemoryDeduplicator
from publisher.kafka import KafkaPublisher
from runner import IngestionRunner
from settings import settings
from sources.digitraffic import DigitrafficHistoryReplaySource
from transformers.digitraffic import DigitrafficTransformer


def main() -> None:
    runner = IngestionRunner(
        source=DigitrafficHistoryReplaySource(replay_start=datetime.now(), csv_paths=settings.digitraffic_sources),
        transformer=DigitrafficTransformer(),
        publisher=KafkaPublisher(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            topic=settings.kafka_topic,
        ),
        deduplicator=InMemoryDeduplicator(),
    )

    heartbeat = os.getenv("HEARTBEAT_PATH")
    fetch_interval = settings.polling_seconds_timeout

    published = False
    while True:
        start = time.time()

        try:
            rows = runner.run_once()
            published = published or bool(rows)
            if heartbeat and published:
                Path(heartbeat).touch()
            print("[Runner] done...")
        except Exception as e:
            print(f"[Runner] error: {e}")

        # A fair way to calculate latency, taking pipeline delay into account.
        elapsed = time.time() - start
        sleep_time = max(0, fetch_interval - elapsed)
        time.sleep(sleep_time)


if __name__ == "__main__":
    main()
