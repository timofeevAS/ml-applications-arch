# How to deploy.
## Manual
### 1. Build fronted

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
DIGITRAFFIC_SOURCES='{"20002":"../db/data.csv"}' python3 main.py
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