"""Phase 7 SQLite persistence for versioned evaluation datasets, detailed lab runs, and human reviews."""

from __future__ import annotations

import json
import uuid
from typing import Any

from repomind.contracts import utc_now
from repomind.storage.database import DatabaseManager


class EvalLabStore:
    """Repository-isolated storage for Phase 7 Testing Lab datasets, runs, and reviews."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self.db.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS eval_datasets (
                    id TEXT PRIMARY KEY,
                    repository_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    description TEXT,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS eval_dataset_cases (
                    id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    repository_id TEXT NOT NULL,
                    snapshot_id TEXT,
                    question TEXT NOT NULL,
                    expected_files_json TEXT NOT NULL DEFAULT '[]',
                    expected_symbols_json TEXT NOT NULL DEFAULT '[]',
                    category TEXT NOT NULL DEFAULT 'SYMBOL_SEARCH',
                    difficulty TEXT NOT NULL DEFAULT 'medium',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (dataset_id) REFERENCES eval_datasets(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS eval_lab_runs (
                    id TEXT PRIMARY KEY,
                    repository_id TEXT NOT NULL,
                    dataset_id TEXT NOT NULL,
                    dataset_version INTEGER NOT NULL,
                    snapshot_id TEXT,
                    status TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    cases_json TEXT NOT NULL,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS eval_human_reviews (
                    id TEXT PRIMARY KEY,
                    repository_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    evidence_relevant INTEGER NOT NULL DEFAULT 1,
                    citation_supported INTEGER NOT NULL DEFAULT 1,
                    failure_category TEXT,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_eval_ds_repo ON eval_datasets(repository_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_eval_runs_repo ON eval_lab_runs(repository_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_eval_reviews_run ON eval_human_reviews(repository_id, run_id);
                """
            )

    def create_dataset(
        self,
        repository_id: str,
        *,
        name: str,
        description: str = "",
        tags: list[str] | None = None,
        version: int = 1,
    ) -> dict[str, Any]:
        now = utc_now().isoformat()
        ds_id = f"ds-{uuid.uuid4().hex[:12]}"
        clean_name = (name.strip() or "Untitled Dataset")[:120]
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO eval_datasets (id, repository_id, name, version, description, tags_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ds_id, repository_id, clean_name, version, description, json.dumps(tags or []), now, now),
            )
        return {
            "id": ds_id,
            "repository_id": repository_id,
            "name": clean_name,
            "version": version,
            "description": description,
            "tags": tags or [],
            "case_count": 0,
            "created_at": now,
            "updated_at": now,
        }

    def list_datasets(self, repository_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT d.id, d.repository_id, d.name, d.version, d.description, d.tags_json, d.created_at, d.updated_at,
                       (SELECT COUNT(*) FROM eval_dataset_cases c WHERE c.dataset_id = d.id) AS case_count
                FROM eval_datasets d
                WHERE d.repository_id = ?
                ORDER BY d.updated_at DESC
                """,
                (repository_id,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "repository_id": r["repository_id"],
                "name": r["name"],
                "version": int(r["version"]),
                "description": r["description"] or "",
                "tags": json.loads(r["tags_json"] or "[]"),
                "case_count": int(r["case_count"] or 0),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def get_dataset(self, repository_id: str, dataset_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM eval_datasets WHERE repository_id = ? AND id = ?",
                (repository_id, dataset_id),
            ).fetchone()
            if r is None:
                return None
            case_rows = conn.execute(
                "SELECT * FROM eval_dataset_cases WHERE repository_id = ? AND dataset_id = ? ORDER BY created_at ASC",
                (repository_id, dataset_id),
            ).fetchall()
        cases = [
            {
                "id": c["id"],
                "dataset_id": c["dataset_id"],
                "snapshot_id": c["snapshot_id"],
                "question": c["question"],
                "expected_files": json.loads(c["expected_files_json"] or "[]"),
                "expected_symbols": json.loads(c["expected_symbols_json"] or "[]"),
                "category": c["category"],
                "difficulty": c["difficulty"],
                "tags": json.loads(c["tags_json"] or "[]"),
                "created_at": c["created_at"],
            }
            for c in case_rows
        ]
        return {
            "id": r["id"],
            "repository_id": r["repository_id"],
            "name": r["name"],
            "version": int(r["version"]),
            "description": r["description"] or "",
            "tags": json.loads(r["tags_json"] or "[]"),
            "case_count": len(cases),
            "cases": cases,
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def add_case(
        self,
        repository_id: str,
        dataset_id: str,
        *,
        question: str,
        expected_files: list[str] | None = None,
        expected_symbols: list[str] | None = None,
        category: str = "SYMBOL_SEARCH",
        difficulty: str = "medium",
        tags: list[str] | None = None,
        snapshot_id: str | None = None,
    ) -> dict[str, Any] | None:
        ds = self.get_dataset(repository_id, dataset_id)
        if ds is None:
            return None
        q_norm = question.strip().lower()
        for existing in ds["cases"]:
            if existing["question"].strip().lower() == q_norm:
                raise ValueError(f"Duplicate test case question already exists: {question[:60]}")
        now = utc_now().isoformat()
        case_id = f"case-{uuid.uuid4().hex[:10]}"
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO eval_dataset_cases (
                    id, dataset_id, repository_id, snapshot_id, question,
                    expected_files_json, expected_symbols_json, category, difficulty, tags_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    case_id,
                    dataset_id,
                    repository_id,
                    snapshot_id,
                    question.strip(),
                    json.dumps([p.replace("\\", "/") for p in (expected_files or [])]),
                    json.dumps(expected_symbols or []),
                    category,
                    difficulty,
                    json.dumps(tags or []),
                    now,
                ),
            )
            conn.execute(
                "UPDATE eval_datasets SET version = version + 1, updated_at = ? WHERE id = ? AND repository_id = ?",
                (now, dataset_id, repository_id),
            )
        return {
            "id": case_id,
            "dataset_id": dataset_id,
            "question": question.strip(),
            "expected_files": expected_files or [],
            "expected_symbols": expected_symbols or [],
            "category": category,
            "difficulty": difficulty,
            "tags": tags or [],
            "created_at": now,
        }

    def delete_dataset(self, repository_id: str, dataset_id: str) -> bool:
        with self.db.connect() as conn:
            cur = conn.execute(
                "DELETE FROM eval_datasets WHERE repository_id = ? AND id = ?",
                (repository_id, dataset_id),
            )
            return cur.rowcount > 0

    def save_run(self, run: dict[str, Any]) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO eval_lab_runs (
                    id, repository_id, dataset_id, dataset_version, snapshot_id,
                    status, summary_json, cases_json, config_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run["id"],
                    run["repository_id"],
                    run["dataset_id"],
                    int(run["dataset_version"]),
                    run.get("snapshot_id"),
                    run.get("status", "COMPLETED"),
                    json.dumps(run["summary"]),
                    json.dumps(run["cases"]),
                    json.dumps(run.get("config", {})),
                    run["created_at"],
                ),
            )

    def list_runs(self, repository_id: str, *, limit: int = 30) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, repository_id, dataset_id, dataset_version, snapshot_id,
                       status, summary_json, config_json, created_at
                FROM eval_lab_runs
                WHERE repository_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "repository_id": r["repository_id"],
                "dataset_id": r["dataset_id"],
                "dataset_version": int(r["dataset_version"]),
                "snapshot_id": r["snapshot_id"],
                "status": r["status"],
                "summary": json.loads(r["summary_json"]),
                "config": json.loads(r["config_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def get_run(self, repository_id: str, run_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM eval_lab_runs WHERE repository_id = ? AND id = ?",
                (repository_id, run_id),
            ).fetchone()
        if r is None:
            return None
        return {
            "id": r["id"],
            "repository_id": r["repository_id"],
            "dataset_id": r["dataset_id"],
            "dataset_version": int(r["dataset_version"]),
            "snapshot_id": r["snapshot_id"],
            "status": r["status"],
            "summary": json.loads(r["summary_json"]),
            "cases": json.loads(r["cases_json"]),
            "config": json.loads(r["config_json"] or "{}"),
            "created_at": r["created_at"],
        }

    def save_review(
        self,
        repository_id: str,
        *,
        run_id: str,
        case_id: str,
        verdict: str,
        evidence_relevant: bool = True,
        citation_supported: bool = True,
        failure_category: str | None = None,
        comment: str = "",
    ) -> dict[str, Any]:
        now = utc_now().isoformat()
        rid = f"rev-{uuid.uuid4().hex[:12]}"
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO eval_human_reviews (
                    id, repository_id, run_id, case_id, verdict,
                    evidence_relevant, citation_supported, failure_category, comment, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    repository_id,
                    run_id,
                    case_id,
                    verdict,
                    1 if evidence_relevant else 0,
                    1 if citation_supported else 0,
                    failure_category,
                    comment,
                    now,
                ),
            )
        return {
            "id": rid,
            "repository_id": repository_id,
            "run_id": run_id,
            "case_id": case_id,
            "verdict": verdict,
            "evidence_relevant": evidence_relevant,
            "citation_supported": citation_supported,
            "failure_category": failure_category,
            "comment": comment,
            "created_at": now,
        }

    def list_reviews(self, repository_id: str, *, run_id: str | None = None) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if run_id:
                rows = conn.execute(
                    "SELECT * FROM eval_human_reviews WHERE repository_id = ? AND run_id = ? ORDER BY created_at DESC",
                    (repository_id, run_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM eval_human_reviews WHERE repository_id = ? ORDER BY created_at DESC LIMIT 100",
                    (repository_id,),
                ).fetchall()
        return [
            {
                "id": r["id"],
                "repository_id": r["repository_id"],
                "run_id": r["run_id"],
                "case_id": r["case_id"],
                "verdict": r["verdict"],
                "evidence_relevant": bool(r["evidence_relevant"]),
                "citation_supported": bool(r["citation_supported"]),
                "failure_category": r["failure_category"],
                "comment": r["comment"] or "",
                "created_at": r["created_at"],
            }
            for r in rows
        ]
