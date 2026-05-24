from datetime import UTC, datetime

from app.database import get_connection
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


class FakeCursor:
    def __init__(self):
        self.query = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        pass

    def execute(self, query: str, params: list[object] | None = None):
        self.query = query
        self.params = params

    def fetchone(self):
        if "COUNT(*) AS points_count" in self.query:
            return {
                "points_count": 3,
                "missing_count": 1,
                "recovered_count": 1,
                "not_recovered_count": 1,
            }

        return None

    def fetchall(self):
        if "FROM sensors" in self.query:
            return [
                {
                    "id": 2,
                    "name": "sensor_20002",
                    "source": "digitraffic",
                    "unit": "veh/h",
                }
            ]

        if "FROM measurements" in self.query:
            return [
                {
                    "timestamp": datetime(2022, 1, 1, 0, 0, 0, tzinfo=UTC),
                    "value": 0.0,
                    "is_recovered": False,
                    "metadata": {},
                },
                {
                    "timestamp": datetime(2022, 1, 1, 0, 0, 1, tzinfo=UTC),
                    "value": None,
                    "is_recovered": False,
                    "metadata": {},
                },
                {
                    "timestamp": datetime(2022, 1, 1, 0, 0, 2, tzinfo=UTC),
                    "value": 1.5,
                    "is_recovered": True,
                    "metadata": {"source": "test"},
                },
            ]

        return []


class FakeConnection:
    def cursor(self):
        return FakeCursor()


def override_get_connection():
    return FakeConnection()


def test_get_sensors():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/sensors")

        assert response.status_code == 200

        data = response.json()

        assert isinstance(data, list)
        assert data == [
            {
                "id": 2,
                "name": "sensor_20002",
                "source": "digitraffic",
                "unit": "veh/h",
            }
        ]

    finally:
        app.dependency_overrides.clear()


def test_get_sensor_readings():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get(
            "/api/sensors/2/readings"
            "?from=2022-01-01T00:00:00Z"
            "&to=2022-01-01T00:00:10Z"
        )

        assert response.status_code == 200

        data = response.json()

        assert isinstance(data, list)
        assert data == [
            {
                "timestamp": "2022-01-01T00:00:00Z",
                "value": 0.0,
                "is_recovered": False,
                "metadata": {},
            },
            {
                "timestamp": "2022-01-01T00:00:01Z",
                "value": None,
                "is_recovered": False,
                "metadata": {},
            },
            {
                "timestamp": "2022-01-01T00:00:02Z",
                "value": 1.5,
                "is_recovered": True,
                "metadata": {"source": "test"},
            },
        ]

    finally:
        app.dependency_overrides.clear()

def test_get_sensor_summary():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/sensors/2/summary")

        assert response.status_code == 200

        data = response.json()

        assert data == {
            "sensor_id": 2,
            "points_count": 3,
            "missing_count": 1,
            "recovered_count": 1,
            "not_recovered_count": 1,
        }

    finally:
        app.dependency_overrides.clear()

def test_get_sensor_readings_requires_date_range():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/sensors/2/readings")

        assert response.status_code == 400
        assert response.json() == {
            "detail": "Query parameters 'from' and 'to' are required."
        }

    finally:
        app.dependency_overrides.clear()
