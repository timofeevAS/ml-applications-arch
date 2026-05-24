import pandas as pd
import psycopg

CSV_PATH = "data.csv"

DB_DSN = "host=localhost port=15432 dbname=tsdb user=user password=password"

SENSOR_SOURCE = "digitraffic"
SENSOR_NAME = "sensor_20002"
SENSOR_UNIT = "veh/h"

CHUNK_SIZE = 100_000


def prepare_chunk(df: pd.DataFrame, sensor_id: int) -> list[dict]:
    df["measured_time"] = pd.to_datetime(df["measured_time"], utc=True)
    df["vehicle_count_last_hour"] = df["vehicle_count_last_hour"].where(pd.notnull(df["vehicle_count_last_hour"]), None)

    return [
        {
            "measured_at": row["measured_time"].to_pydatetime(),
            "value": row["vehicle_count_last_hour"],
            "sensor_id": sensor_id,
        }
        for _, row in df.iterrows()
    ]


def main():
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

            for chunk in pd.read_csv(CSV_PATH, chunksize=CHUNK_SIZE):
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