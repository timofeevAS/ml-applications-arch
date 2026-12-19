FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/db

COPY db/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY db/fill_db.py ./
USER 10001:10001
ENTRYPOINT ["python", "fill_db.py"]
