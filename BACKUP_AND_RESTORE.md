# Backup & Restore Guide

RepoMind stores repository metadata, snapshots, graphs, FTS5 chunks, conversations, evaluation datasets/runs, human reviews, and impact reports inside SQLite databases under `data/repositories/`.

## Online WAL-Safe Backup

**Via API:**
```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/system/backup?repository_id=<repo_id>"
```

**Via CLI (all repositories):**
```powershell
python scripts\backup_db.py --data-dir data
```

Both methods use Python's `sqlite3.Connection.backup()` (safe while WAL mode is active) and verify backups using `PRAGMA integrity_check;`. Backups are saved under `data/backups/`.

> Note: Source code files of registered local repositories are **not** duplicated inside SQLite backups; back them up separately (e.g., via Git).

## Restore

1. Stop the RepoMind backend process.
2. Copy the desired `.sqlite3` backup from `data/backups/` over the target repository DB path under `data/repositories/<repo_id>/`.
3. Remove stale `-wal` and `-shm` sidecar files if present.
4. Restart RepoMind and verify `GET /ready`.
