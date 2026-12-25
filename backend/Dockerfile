FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash repomind

WORKDIR /app/backend
COPY backend/pyproject.toml ./
COPY backend/src ./src
RUN pip install --no-cache-dir ".[all]"

RUN mkdir -p /app/data && chown -R repomind:repomind /app
USER repomind

ENV REPOMIND_DATA_DIR=/app/data \
    REPOMIND_ENVIRONMENT=production \
    REPOMIND_LOG_LEVEL=INFO \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/ready || exit 1

CMD ["uvicorn", "repomind.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
