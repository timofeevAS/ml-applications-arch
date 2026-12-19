FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/ingestion

COPY ingestion/requirements-runtime.txt ./
RUN pip install --no-cache-dir -r requirements-runtime.txt

COPY ingestion/ ./
USER 10001:10001
CMD ["python", "main.py"]
