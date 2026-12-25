# RepoMind Deployment Guide

## 1. Local Single-Port Mode (Recommended for MVP / Demo)

```powershell
cd frontend
npm ci
npm run build

cd ../backend
$env:PYTHONPATH = "$PWD\src"
$env:REPOMIND_DATA_DIR = "$PWD\..\data"
# Optional: set $env:REPOMIND_GEMINI_API_KEY = "..." (kept strictly backend-only)
python -m uvicorn repomind.api.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Verify health via `GET /health` and readiness via `GET /ready`.

## 2. Docker Production Build

```bash
docker build -f backend/Dockerfile -t repomind-backend:latest .
docker build -f frontend/Dockerfile -t repomind-frontend:latest .
```

Mount a persistent volume at `/app/data` and pass `REPOMIND_GEMINI_API_KEY` via environment / secret store (never bake into image layers).
For public exposure, place behind a TLS-terminating reverse proxy with authentication.
