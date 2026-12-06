# Pinned base image + pinned dependencies => reproducible build
FROM python:3.12.7-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONHASHSEED=0 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

COPY src ./src
COPY tests ./tests
COPY data ./data
COPY scripts ./scripts

# Default: full end-to-end pipeline (tests -> sample pricing -> stress run -> benchmark)
CMD ["sh", "scripts/run_all.sh"]
