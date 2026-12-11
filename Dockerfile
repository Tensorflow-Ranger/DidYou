FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# tasks.db lives on the mounted Fly volume (set via DB_PATH in fly.toml)
CMD ["python", "main.py"]
