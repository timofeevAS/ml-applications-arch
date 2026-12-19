FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/recovery-consumer

COPY recovery-consumer/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p /app/storage/recovery_jobs && chown 10001:10001 /app/storage/recovery_jobs
COPY pyproject.toml /app/
COPY ml_core /app/ml_core
COPY recovery-consumer/ ./
USER 10001:10001
CMD ["python", "-m", "entrypoints.main_consumer"]
