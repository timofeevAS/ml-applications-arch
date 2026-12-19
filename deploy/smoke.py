"""Check an isolated deployment running the bundled demo against an empty database."""

import csv
import json
import subprocess
import sys
import time
from pathlib import Path

DEMO = Path(__file__).with_name("demo.csv")


def request(url, *args):
    return subprocess.check_output(
        ["curl", "--fail", "--silent", "--show-error", "--max-time", "8", *args, url],
        text=True,
    )


def check(base, timeout=45):
    if "/assets/" not in request(base + "/"):
        raise SystemExit("Frontend assets missing from index")
    api = base + "/api"
    deadline = time.monotonic() + timeout
    while True:
        sensors = json.loads(request(api + "/sensors"))
        if sensors:
            sensor = sensors[0]["id"]
            summary = json.loads(request(f"{api}/sensors/{sensor}/summary"))
            if summary["recovered_count"] >= 2:
                break
        if time.monotonic() >= deadline:
            raise SystemExit("Stream timeout: check ingestion, Kafka, consumer and stream-worker")
        time.sleep(1)
    print("Stream recovery OK", flush=True)

    job = json.loads(request(api + "/recovery-jobs", "-F", f"sensor_id={sensor}", "-F", f"file=@{DEMO}"))
    url = f"{api}/recovery-jobs/{job['job_id']}"
    deadline = time.monotonic() + timeout
    while True:
        status = json.loads(request(url))["status"]
        if status == "done":
            break
        if status == "error" or time.monotonic() >= deadline:
            raise SystemExit(f"Batch job {job['job_id']} status={status}: check batch-worker and Kafka")
        time.sleep(1)

    result = csv.DictReader(request(url + "/result").splitlines())
    with DEMO.open() as source:
        for i, (row, actual) in enumerate(zip(csv.DictReader(source), result, strict=True)):
            missing = not row["vehicle_count_last_hour"]
            if (actual["measured_time"] != row["measured_time"]
                    or actual["is_recovered"].lower() != str(missing).lower()
                    or float(actual["vehicle_count_last_hour"]) != 100 + i % 30):
                raise SystemExit(f"Incorrect recovery result at row {i + 1}")
    print("Batch recovery and result download OK")


if __name__ == "__main__":
    check(sys.argv[1])
