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
        if "FROM sensors" in self.query:
            return {"id": 2}

        if "FROM batch_job_status" in self.query:
            return {"id": 1}

        if "INSERT INTO batch_jobs" in self.query:
            return {
                "id": 1,
                "input_file": "../storage/recovery_jobs/input/test.csv",
                "result_file": None,
                "sensor_id": 2,
            }
        if "JOIN batch_job_status" in self.query:
            if self.params == [999999]:
                return None

            return {
                "job_id": 1,
                "sensor_id": 2,
                "status": "created",
                "input_file": "../storage/recovery_jobs/input/test.csv",
                "result_file": None,
            }

        return None


class FakeConnection:
    def cursor(self):
        return FakeCursor()

    def commit(self):
        pass


def override_get_connection():
    return FakeConnection()


def test_create_recovery_job():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.post(
            "/api/recovery-jobs",
            data={"sensor_id": "2"},
            files={
                "file": (
                    "test.csv",
                    "measured_time,vehicle_count_last_hour\n2022-01-01T00:00:00Z,10",
                    "text/csv",
                )
            },
        )

        assert response.status_code == 201

        data = response.json()

        assert data["job_id"] == 1
        assert data["sensor_id"] == 2
        assert data["status"] == "created"
        assert data["result_file"] is None
        assert data["input_file"].endswith(".csv")

    finally:
        app.dependency_overrides.clear()

def test_get_recovery_job():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/recovery-jobs/1")

        assert response.status_code == 200

        data = response.json()

        assert data == {
            "job_id": 1,
            "sensor_id": 2,
            "status": "created",
            "input_file": "../storage/recovery_jobs/input/test.csv",
            "result_file": None,
        }

    finally:
        app.dependency_overrides.clear()

def test_get_recovery_job_not_found():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/recovery-jobs/999999")

        assert response.status_code == 404
        assert response.json() == {
            "detail": "Recovery job with id=999999 was not found."
        }

    finally:
        app.dependency_overrides.clear()

