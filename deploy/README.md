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

Fill db with mocked data.
```bash
cd db/
pip install -r requirements.txt
python3 fill_db.py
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

### 4. TODO


Then start the backend as usual. FastAPI serves the built SPA from `frontend/dist`,
while API routes stay under `/api`.