"""Ground-truth benchmark dataset models and JSON/SQLite persistence."""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field

from repomind.contracts import utc_now
from repomind.storage.database import DatabaseManager


class DatasetType(str, Enum):
    """Evaluation dataset categories from Section 12."""

    DETERMINISTIC = "deterministic"
    SEMANTIC = "semantic"
    CHANGE_IMPACT = "change_impact"


class CitationExpectation(BaseModel):
    """Expected source file and line citation for an evaluation case."""

    file_path: str
    line: int = Field(..., ge=1)


class EvaluationCase(BaseModel):
    """Single benchmark question with verifiable ground-truth expectations."""

    id: str = Field(..., min_length=1)
    dataset_type: DatasetType
    question: str = Field(..., min_length=1)
    root_symbol: str | None = None
    expected_symbols: list[str] = Field(default_factory=list)
    expected_dependencies: list[str] = Field(default_factory=list)
    expected_edges: list[tuple[str, str, str]] = Field(default_factory=list)  # (src_qname, dst_qname, rel)
    expected_execution_path: list[str] = Field(default_factory=list)
    expected_impact_nodes: list[str] = Field(default_factory=list)
    expected_citations: list[CitationExpectation] = Field(default_factory=list)


class GroundTruthDataset(BaseModel):
    """Collection of ground-truth evaluation cases for a repository."""

    name: str
    repository_id: str | None = None
    cases: list[EvaluationCase] = Field(default_factory=list)

    def save_json(self, path: Path) -> None:
        """Persist dataset to a JSON file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load_json(cls, path: Path) -> GroundTruthDataset:
        """Load dataset from a JSON file."""
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_cases_to_db(
    db: DatabaseManager,
    repository_id: str,
    cases: list[EvaluationCase],
) -> None:
    """Persist evaluation cases into SQLite evaluation_cases table."""
    now_iso = utc_now().isoformat()
    with db.connect() as conn:
        conn.executemany(
            """
            INSERT INTO evaluation_cases (
                id, repository_id, dataset_type, question, expected_payload, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                dataset_type = excluded.dataset_type,
                question = excluded.question,
                expected_payload = excluded.expected_payload
            """,
            [
                (
                    c.id,
                    repository_id,
                    c.dataset_type.value,
                    c.question,
                    c.model_dump_json(),
                    now_iso,
                )
                for c in cases
            ],
        )


def load_cases_from_db(db: DatabaseManager, repository_id: str) -> list[EvaluationCase]:
    """Load stored EvaluationCases for repository_id from SQLite."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT expected_payload
            FROM evaluation_cases
            WHERE repository_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (repository_id,),
        ).fetchall()
    return [EvaluationCase.model_validate(json.loads(r["expected_payload"])) for r in rows]
