# Operations Runbook

## Health & Monitoring Endpoints

- `GET /health` — Lightweight process liveness check.
- `GET /ready` — Confirms SQLite data directory is accessible and repositories can be listed (no Gemini call).
- `GET /api/system/status` — Returns version, environment, uptime, registered repo count, and Gemini configuration status (zero secrets or filesystem paths).

## Common Incidents

### Gemini Outage / Rate Limits (`429`)
RepoMind remains fully usable for browsing, AST graphs, Code Explorer, FTS5 search, Change Impact, and Testing Lab. The AI Assistant falls back automatically to deterministic local synthesis grounded in retrieved graph evidence.

### Disk Growth
- Periodically prune old backup files under `data/backups/`.
- Delete unused test evaluation datasets or old conversations via UI/API.

### Unresponsive Startup
Verify `REPOMIND_DATA_DIR` permissions and run `python scripts/backup_db.py --data-dir data` to inspect SQLite `PRAGMA integrity_check`.
