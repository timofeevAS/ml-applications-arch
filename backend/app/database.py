import os
from collections.abc import Generator

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    os.getenv("DB_DSN", "postgresql://user:password@localhost:15432/tsdb"),
)


def get_connection() -> Generator[psycopg.Connection, None, None]:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
        yield connection
