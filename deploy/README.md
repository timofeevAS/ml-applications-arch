# Deployment

## CI

GitHub Actions runs `.github/workflows/ci.yml` on pushes and pull requests. It checks `general` and `backend` with Ruff, runs Python tests, builds the three application images and calls `./deploy/check.sh` against an isolated Compose project. The ingestion tests marked `external` depend on the public Digitraffic API and are excluded from this gate. Run them separately with `python -m pytest -m external tests` from the `ingestion` directory if needed.

## Jenkins on OpenStack

Configure **Pipeline script from SCM** with Git, repository `https://github.com/timofeevAS/ml-applications-arch.git`, credentials `None`, branch `*/deploy` and script path `Jenkinsfile`. Use a trusted branch because the agent has Docker access to the VM.

The `sensor-recovery-agent` node needs Git, Bash, curl, Python 3.12 with venv, Docker and Compose. On Ubuntu 24.04 install missing packages with `sudo apt install python3-venv curl`. Run **Build Now** first. With `DEPLOY` unchecked, the pipeline ends after the isolated smoke test. All stages use the same Docker daemon and local images named with the Git commit SHA.

### One-time server setup

Keep the manual project `ml-arch-app` on port 8000. Jenkins uses `ml-arch-prod` on port 8001 with independent named volumes. From the manual checkout on the application VM, prepare the production directory and CSV.

```bash
sudo install -d -o jenkins -g jenkins /opt/sensor-recovery/{db,models}
sudo chown jenkins:jenkins /opt/sensor-recovery
sudo install -m 644 db/data_sample.csv /opt/sensor-recovery/db/data_sample.csv
sudo -u jenkins nano /opt/sensor-recovery/.env
```

Set these keys in the production file. Generate a unique `APP_DB_PASSWORD` before first startup and retain it across updates. Restrict the file with `sudo chmod 600 /opt/sensor-recovery/.env`.

```dotenv
APP_HOST=0.0.0.0
APP_PORT=8001
APP_DATA_DIR=./db
APP_MODEL_DIR=./models
DIGITRAFFIC_SOURCES='{"20002":"/data/data_sample.csv"}'
POLLING_SECONDS_TIMEOUT=1
```

Select **Build with Parameters** and enable `DEPLOY` to update the VM after tests pass. Jenkins runs `deploy/release.sh`, installs Compose, SQL and demo files and starts the tested images without rebuilding. Check status with `docker compose -p ml-arch-prod -f /opt/sensor-recovery/docker-compose.app.yml ps -a`. There is no automatic rollback.

## Deploy

Run `./deploy/deploy.sh` from the repository root with Bash and Docker Compose. Compose builds and starts the application and waits up to 150 seconds for service readiness. An unsuccessful update is not automatically rolled back.

## Optional smoke test

Run `./deploy/check.sh` independently with Bash, Docker Compose, Python 3.10+ and curl. It uses already built images. To test code changes before deployment, first run `docker compose -f docker-compose.app.yml build backend ingestion consumer`. The workers share the consumer image.

The script starts a temporary project with its own database, Kafka, file volume and random localhost port. It runs `deploy/smoke.py` against the temporary API to verify streaming and batch recovery with the bundled demo. On exit it removes the temporary project and its volumes. Allow enough memory for a second stack if the application is already running.

The temporary test covers short gaps with linear interpolation. It does not validate trained model files, a custom replay dataset or existing target data. The target receives no synthetic batch job. The optional historical import remains a separate command.

## What Compose monitors

| Service | Signal |
| --- | --- |
| TimescaleDB, Kafka | PostgreSQL accepts connections and the broker answers a topic listing |
| Backend | A request to `/api/sensors` successfully reads the database |
| Ingestion | At least one acknowledged publish, then successful replay cycles. End of file is normal. |
| Consumer and batch worker | Kafka partition assignment and loop progress, with a database query on idle polls |
| Stream worker | Completed database read, processing and commit, including idle cycles |

Worker checks inspect a timestamp on a container-local temporary filesystem every five seconds. The freshness window is the polling interval plus 30 seconds, or plus `APP_BATCH_TIMEOUT` (default 300 seconds) for batch processing. Increase this allowance for longer jobs. A stale timestamp can indicate a blocked loop. Use the optional smoke test to check the results of processing.

Inspect status with `docker compose -f docker-compose.app.yml ps -a`. An unhealthy status alone does not trigger the `unless-stopped` restart policy. Inspect logs before restarting the affected service.

## Full application with Docker Compose

Run from the repository root. Docker Compose creates the `ml-arch-app` project with a separate network and volumes. The manual deployment uses a different database. Only the backend publishes a host port.

```bash
docker compose -f docker-compose.app.yml up -d --build --wait
docker compose -f docker-compose.app.yml ps -a
curl -fsS http://127.0.0.1:8000/api/sensors
```

Open [the application](http://127.0.0.1:8000/). If port 8000 is occupied, set `APP_PORT=8001` in the root `.env` and use port 8001. No env file is required for the demo.

`db-init` applies the schema and job statuses in one transaction. Once Kafka is healthy, `kafka-init` creates any missing measurement and recovery topics before consumers join their groups. Both initialization containers should exit with code 0. The backend checks database access through `/api/sensors`. Allow a few seconds for the first sensor to appear.

The built-in [demo.csv](demo.csv) contains 120 synthetic readings, including 12 gaps of one second each in six pairs. Ingestion reads one row per second and stops publishing at EOF. To test batch recovery, select the sensor in the UI and upload the same CSV.

For a longer replay, copy your CSV to `db/data_sample.csv` on the host. Update the following keys in the existing root `.env` and run `./deploy/deploy.sh` again. The server's existing `.env` is ignored by Git and must be updated separately.

```dotenv
APP_DATA_DIR=./db
DIGITRAFFIC_SOURCES='{"20002":"/data/data_sample.csv"}'
POLLING_SECONDS_TIMEOUT=1
```

Use container paths in the JSON mapping. For multiple sensors, use e.g. `{"20002":"/data/20002.csv","23001":"/data/23001.csv"}`. The smoke test always uses the built-in demo.

| Root .env key | Default | Purpose |
| --- | --- | --- |
| `APP_PORT` | `8000` | Local HTTP port |
| `APP_DB_PASSWORD` | `password` | Local database password, set before first initialization |
| `APP_DATA_DIR` | `./db` | Host directory mounted read-only at `/data` |
| `DIGITRAFFIC_SOURCES` | `{"20002":"/demo.csv"}` | Station IDs and CSV paths inside the ingestion container |
| `POLLING_SECONDS_TIMEOUT` | `1` | Seconds between replayed rows |
| `APP_MODEL_DIR` | `./artifacts/outage_model_comparison/models` | Host directory mounted read-only at `/models` for both workers |

The demo uses linear interpolation. Recovery intervals over ten minutes require trained model files. The stack uses internal addresses `kafka:9093` and `timescaledb:5432` independently of the manual connection settings.

### Optional historical import

Each invocation creates a new sensor and imports rows into `measurements_history`. The live chart reads `measurements`. Use a file present in `APP_DATA_DIR`, or omit `--csv /data/data_sample.csv` to import the built-in demo.

```bash
docker compose -f docker-compose.app.yml run --rm --build db-seed --csv /data/data_sample.csv
```

### Inspect and stop

```bash
docker compose -f docker-compose.app.yml exec -T timescaledb psql -U user -d tsdb -c "SELECT count(*), count(*) FILTER (WHERE is_recovered) AS recovered FROM measurements;"
docker compose -f docker-compose.app.yml logs --tail 30 consumer stream-worker batch-worker
docker compose -f docker-compose.app.yml down
```

Stopping with `down` preserves PostgreSQL, Kafka and recovery files. Starting ingestion again replays the CSV from the beginning with a new start time.

## Build Docker images

Run these commands from the repository root. All images use the root build context and the same `.dockerignore`.

```bash
docker build -f backend/Dockerfile -t ml-arch/backend:local .
docker build -f ingestion/Dockerfile -t ml-arch/ingestion:local .
docker build -f recovery-consumer/Dockerfile -t ml-arch/recovery-consumer:local .
docker build -f db/Dockerfile -t ml-arch/db:local .
```

| Image | Default process | Runtime inputs |
| --- | --- | --- |
| `backend` | FastAPI on port 8000, serving the React build | Database, Kafka and shared recovery files |
| `ingestion` | CSV replay | Kafka and a read-only CSV mount referenced by `DIGITRAFFIC_SOURCES` |
| `recovery-consumer` | Measurement consumer | Database and Kafka |
| `db` | One-off historical import into an initialized database | `DB_DSN` and a mounted CSV selected with `--csv /data/data_sample.csv` |

Use the same recovery image for both workers. Override its command with `python -m entrypoints.main_stream_worker` or `python -m entrypoints.main_batch_worker`. Mount trained models at `ML_MODEL_DIR` for long intervals. Share a writable volume at `/app/storage/recovery_jobs` between backend and batch worker. All images run as UID and GID 10001.

The images exclude local environment files, datasets and model artifacts. Pass configuration when starting containers. The manual setup uses `docker-compose.yml` for Kafka and TimescaleDB only.

To check the frontend and API locally, start the backend and open `http://localhost:8000/` and `http://localhost:8000/api/health`. These two routes work without database or Kafka connections.

```bash
docker run --rm -p 127.0.0.1:8000:8000 ml-arch/backend:local
```

## Manual
### Configuration

Start each command block in the repository root. Copy the example once if you don't already have a local configuration.

```bash
cp -n .env.example .env
cp -n ingestion/.env.example ingestion/.env
```

Python services read the root `.env`. Backend, ingestion and recovery also read their own service directory's `.env`. For the same key, process environment variables take precedence, followed by service settings and then root settings.

- Set `DB_DSN` for the backend, recovery workers and `db/fill_db.py`. The backend also accepts `DATABASE_URL`, which takes priority over `DB_DSN`.
- In `ingestion/.env`, set `DIGITRAFFIC_SOURCES` to a JSON mapping of station IDs to local CSV paths relative to `ingestion/`. For a small replay, use `{"20002":"../db/data_sample.csv"}`. CSV files in `db/` are ignored by Git. The seed script selects its file separately with `--csv`.
- Set `ML_MODEL_DIR` to the directory containing trained models for intervals longer than ten minutes.

The current Compose file runs Kafka and TimescaleDB. When running Python services inside the same Docker network, override `KAFKA_BOOTSTRAP_SERVERS` with `kafka:9093` and use `timescaledb:5432` in `DB_DSN`. Mount the CSV and models and use their container paths. Mount the shared recovery directory at the same absolute path in the backend and batch worker, for example `/storage/recovery_jobs`. Use its `input` and `output` subdirectories for `RECOVERY_JOBS_INPUT_DIR` and `RECOVERY_JOBS_OUTPUT_DIR`.

### 1. Build frontend

Build the frontend once before starting the backend:

```bash
cd frontend
npm install
npm run build
```
### 2. Database
Run to run database (and also Kafka)
```bash
docker compose up -d
```

Run to setup schema
```bash
docker compose exec -T timescaledb psql -U user -d tsdb < db/01_init_schema.sql
docker compose exec -T timescaledb psql -U user -d tsdb < db/02_create_status.sql
```

Load historical measurements from a local CSV. Each run creates a new sensor.

```bash
cd db/
pip install -r requirements.txt
python3 fill_db.py --csv data_sample.csv
```

And wait some time until script working.

*Optional:* for check consistency.
```bash
# Just select all.
docker compose exec -T timescaledb psql -U user -d tsdb \
  -c "SELECT measured_at, value, sensor_id FROM measurements_history ORDER BY measured_at LIMIT 50;"

# Check missing values
docker compose exec -T timescaledb psql -U user -d tsdb \
  -c "SELECT measured_at, value, sensor_id FROM measurements_history WHERE value is null ORDER BY measured_at LIMIT 10;"

# Check amout of inserted data.
docker compose exec -T timescaledb psql -U user -d tsdb \
  -c "SELECT COUNT(*) FROM measurements_history;"
```


### 3. Kafka
Kafka already should be runned with previous
```bash
docker compose up -d
```

But for check it:
```bash
docker compose ps kafka


# This show topics.
docker compose exec -T kafka \
  /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server localhost:9092 \
  --list

# Built-in health check
docker inspect --format '{{.State.Health.Status}}' kafka
```

### 4. Core services
#### 4.1 Recovery consumer
Open several terminal for each step and run:
```bash
cd recovery-consumer
python3 -m entrypoints.main_consumer
```

#### 4.2 Stream worker
```bash
cd recovery-consumer
python3 -m entrypoints.main_stream_worker
```

#### 4.3 Batch worker
```bash
cd recovery-consumer
python3 -m entrypoints.main_batch_worker
```

#### 4.4 Ingestion
```bash
cd ingestion
python3 main.py
```

*Optional:* for check consistency run:
```bash
docker compose exec -T timescaledb psql -U user -d tsdb \
  -c "SELECT * FROM measurements ORDER BY id DESC LIMIT 10;"
```

If something new -> that pipeline: Ingestion -> Kafka -> Consumer -> Database is correct.

### 5. Backend
Open new terminal and run to start backend:
```bash
cd backend
uvicorn app.main:app --reload
```

### 6. Check it
In 127.0.0.1:8000 you can see if success:
![alt text](manual_run.png)
