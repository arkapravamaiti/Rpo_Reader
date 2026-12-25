"""Persistent SQLite storage for reproducible Phase 6 impact analyses."""

from __future__ import annotations

import json
from typing import Any

from repomind.storage.database import DatabaseManager


class ImpactStore:
    """Stores and retrieves immutable Phase 6 impact analysis records per repository."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._ensure_table()

    def _ensure_table(self) -> None:
        with self.db.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS impact_analyses (
                    id TEXT PRIMARY KEY,
                    repository_id TEXT NOT NULL,
                    base_snapshot_id TEXT,
                    target_snapshot_id TEXT,
                    input_mode TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    risk_score INTEGER NOT NULL,
                    affected_count INTEGER NOT NULL DEFAULT 0,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_impact_analyses_repo
                    ON impact_analyses(repository_id, created_at DESC);
                """
            )

    def save(self, report: dict[str, Any]) -> None:
        affected_count = (
            len(report.get("direct_impact", []))
            + len(report.get("indirect_impact", []))
        )
        risk = report.get("risk", {})
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO impact_analyses (
                    id, repository_id, base_snapshot_id, target_snapshot_id,
                    input_mode, risk_level, risk_score, affected_count,
                    report_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report["analysis_id"],
                    report["repository_id"],
                    report.get("base_snapshot_id"),
                    report.get("target_snapshot_id"),
                    report["input_mode"],
                    risk.get("level", "LOW"),
                    int(risk.get("score", 0)),
                    affected_count,
                    json.dumps(report),
                    report["created_at"],
                ),
            )

    def list_by_repo(self, repository_id: str, *, limit: int = 30) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, repository_id, base_snapshot_id, target_snapshot_id,
                       input_mode, risk_level, risk_score, affected_count, created_at
                FROM impact_analyses
                WHERE repository_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get(self, repository_id: str, analysis_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM impact_analyses WHERE repository_id = ? AND id = ?",
                (repository_id, analysis_id),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["report_json"])
