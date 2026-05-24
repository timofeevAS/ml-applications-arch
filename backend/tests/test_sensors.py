from fastapi.testclient import TestClient

from app.database import get_connection
from app.main import app


client = TestClient(app)


class FakeCursor:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        pass

    def execute(self, query: str):
        pass

    def fetchall(self):
        return [
            {
                "id": 2,
                "name": "sensor_20002",
                "source": "digitraffic",
                "unit": "veh/h",
            }
        ]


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
        assert len(data) == 1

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