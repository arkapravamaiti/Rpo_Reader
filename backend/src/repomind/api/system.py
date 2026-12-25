"""Phase 8 readiness, system status, and atomic SQLite backup endpoints."""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from repomind import __version__
from repomind.api.deps import get_service
from repomind.services import RepoMindService

router = APIRouter(tags=["system"])
_START_TIME = time.monotonic()


@router.get("/ready")
def readiness_check(service: RepoMindService = Depends(get_service)) -> dict[str, object]:
    """Verify application readiness and data-directory accessibility without calling Gemini."""
    data_dir = Path(service.settings.data_dir)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        repos = service.list_repositories()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database/storage unavailable: {type(exc).__name__}") from exc
    return {
        "status": "ready",
        "database_accessible": True,
        "repositories_registered": len(repos),
        "gemini_configured": service.gemini.is_configured,
    }


@router.get("/api/system/status")
def system_status(service: RepoMindService = Depends(get_service)) -> dict[str, object]:
    """Return operational telemetry with zero secrets or internal filesystem paths exposed."""
    repos = service.list_repositories()
    return {
        "app": service.settings.app_name,
        "version": __version__,
        "environment": service.settings.environment,
        "uptime_seconds": round(time.monotonic() - _START_TIME, 1),
        "repositories_count": len(repos),
        "gemini_configured": service.gemini.is_configured,
        "gemini_model": service.gemini.model if service.gemini.is_configured else None,
        "read_only_mode": True,
    }


@router.post("/api/system/backup")
def backup_repository_db(
    repository_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> dict[str, object]:
    """Create a WAL-safe online SQLite backup and verify it with PRAGMA integrity_check."""
    service.get_repository(repository_id)
    src_path = Path(service.settings.get_repository_db_path(repository_id))
    if not src_path.is_file():
        raise HTTPException(status_code=404, detail="Repository database file not found.")

    backup_dir = Path(service.settings.data_dir) / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst_path = backup_dir / f"{repository_id}-{ts}.sqlite3"

    src_conn = sqlite3.connect(src_path, timeout=30.0)
    dst_conn = sqlite3.connect(dst_path, timeout=30.0)
    try:
        src_conn.backup(dst_conn)
        check = dst_conn.execute("PRAGMA integrity_check;").fetchone()
        integrity = check[0] if check else "unknown"
    finally:
        dst_conn.close()
        src_conn.close()

    return {
        "repository_id": repository_id,
        "backup_file": dst_path.name,
        "size_bytes": dst_path.stat().st_size,
        "integrity_check": integrity,
        "created_at": ts,
    }
