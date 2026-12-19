import argparse
import os
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

DEFAULT_CSV_PATH = Path(__file__).resolve().with_name("data.csv")

DB_DSN = os.getenv("DB_DSN", "postgresql://user:password@localhost:15432/tsdb")

SENSOR_SOURCE = "digitraffic"
SENSOR_NAME = "sensor_20002"
SENSOR_UNIT = "veh/h"

CHUNK_SIZE = 100_000


def prepare_chunk(df: pd.DataFrame, sensor_id: int) -> list[dict]:
    timestamps = pd.to_datetime(df["measured_time"], utc=True)
    counts = df["vehicle_count_last_hour"]

    return [
        {
            "measured_at": timestamp.to_pydatetime(),
            "value": None if pd.isna(count) else float(count),
            "sensor_id": sensor_id,
        }
        for timestamp, count in zip(timestamps, counts, strict=True)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Load sensor readings into measurements_history.")
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV_PATH,
        metavar="PATH",
        help="Input CSV path (default: data.csv next to this script).",
    )
    args = parser.parse_args()
    if not args.csv.is_file():
        parser.error(f"CSV file not found: {args.csv}")

    total_loaded = 0

    with psycopg.connect(DB_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO sensors (source, name, unit, created_at)
                VALUES (%s, %s, %s, now())
                RETURNING id;
                """,
                (SENSOR_SOURCE, SENSOR_NAME, SENSOR_UNIT),
            )

            sensor_id = cur.fetchone()[0]
            print(f"Prepare for sensor: {sensor_id}...")

            for chunk in pd.read_csv(args.csv, chunksize=CHUNK_SIZE):
                rows = prepare_chunk(chunk, sensor_id)

                cur.executemany(
                    """
                    INSERT INTO measurements_history (
                        measured_at,
                        value,
                        is_recovered,
                        metadata,
                        created_at,
                        sensor_id
                    )
                    VALUES (
                        %(measured_at)s,
                        %(value)s,
                        false,
                        '{}'::jsonb,
                        now(),
                        %(sensor_id)s
                    );
                    """,
                    rows,
                )

                total_loaded += len(rows)
                print(f"Loaded chunk: {len(rows)}, total: {total_loaded}")

    print(f"Loaded {total_loaded} measurements for new sensor.")


if __name__ == "__main__":
    main()
