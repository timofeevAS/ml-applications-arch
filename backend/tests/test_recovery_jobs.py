from app.database import get_connection
from app.api import recovery_jobs
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


class FakeCursor:
    result_file_path = "../storage/recovery_jobs/output/test_result.csv"
    result_status = "done"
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
        if "batch_jobs.result_file" in self.query and "batch_jobs.input_file" not in self.query:
            if self.params == [999999]:
                return None

            return {
                "status": self.result_status,
                "result_file": self.result_file_path,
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
    def fetchall(self):
        if "FROM batch_jobs" in self.query and "JOIN batch_job_status" in self.query:
            return [
                {
                    "job_id": 1,
                    "sensor_id": 2,
                    "status": "done",
                    "input_file": "../storage/recovery_jobs/input/test.csv",
                    "result_file": "../storage/recovery_jobs/output/test_result.csv",
                },
                {
                    "job_id": 2,
                    "sensor_id": 2,
                    "status": "created",
                    "input_file": "../storage/recovery_jobs/input/test_2.csv",
                    "result_file": None,
                },
            ]

        return []


class FakeConnection:
    def cursor(self):
        return FakeCursor()

    def commit(self):
        pass


def override_get_connection():
    return FakeConnection()


def test_create_recovery_job(monkeypatch):
    published_jobs = []

    def fake_publish_recovery_job(job):
        published_jobs.append(job)

    monkeypatch.setattr(
        recovery_jobs,
        "publish_recovery_job",
        fake_publish_recovery_job,
    )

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
        assert published_jobs == [
            {
                "job_id": 1,
                "sensor_id": 2,
                "input_file": "../storage/recovery_jobs/input/test.csv",
            }
        ]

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

def test_download_recovery_job_result(tmp_path):
    result_content = (
        "measured_time,vehicle_count_last_hour,is_recovered\n"
        "2022-01-01T00:00:00Z,10,false\n"
        "2022-01-01T00:01:00Z,12,true"
    )
    result_file = tmp_path / "result_job_1.csv"
    result_file.write_text(result_content, encoding="utf-8", newline="\n")

    FakeCursor.result_file_path = str(result_file)
    FakeCursor.result_status = "done"

    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/recovery-jobs/1/result")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/csv")
        assert response.text.replace("\r\n", "\n") == result_content

    finally:
        app.dependency_overrides.clear()
        FakeCursor.result_file_path = "../storage/recovery_jobs/output/test_result.csv"
        FakeCursor.result_status = "done"

def test_download_recovery_job_result_not_ready():
    FakeCursor.result_status = "created"

    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/recovery-jobs/1/result")

        assert response.status_code == 409
        assert response.json() == {
            "detail": "Recovery job result is not ready yet."
        }

    finally:
        app.dependency_overrides.clear()
        FakeCursor.result_status = "done"

def test_get_recovery_jobs():
    app.dependency_overrides[get_connection] = override_get_connection

    try:
        response = client.get("/api/recovery-jobs")

        assert response.status_code == 200

        data = response.json()

        assert data == [
            {
                "job_id": 1,
                "sensor_id": 2,
                "status": "done",
                "input_file": "../storage/recovery_jobs/input/test.csv",
                "result_file": "../storage/recovery_jobs/output/test_result.csv",
            },
            {
                "job_id": 2,
                "sensor_id": 2,
                "status": "created",
                "input_file": "../storage/recovery_jobs/input/test_2.csv",
                "result_file": None,
            },
        ]

    finally:
        app.dependency_overrides.clear()
