"""Source citation accuracy metrics verifying file paths and line numbers."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from repomind.contracts import EvidenceItem
from repomind.evaluation.ground_truth import CitationExpectation


class CitationEvaluationMetrics(BaseModel):
    """Aggregated source citation accuracy metrics."""

    citation_accuracy: float = 1.0
    valid_reference_rate: float = 1.0
    evaluated_cases: int = 0


def compute_citation_accuracy(
    *,
    repo_root: Path,
    case_citations: list[tuple[list[EvidenceItem], list[CitationExpectation]]],
) -> CitationEvaluationMetrics:
    """Verify predicted source_evidence citations against expected citations and actual files."""
    if not case_citations:
        return CitationEvaluationMetrics(evaluated_cases=0)

    root = Path(repo_root).resolve()
    line_count_cache: dict[str, int] = {}

    def _is_valid_file_line(file_path: str | None, line: int | None) -> bool:
        if not file_path or line is None or line < 1:
            return False
        if file_path not in line_count_cache:
            target = (root / Path(file_path)).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                line_count_cache[file_path] = 0
            else:
                line_count_cache[file_path] = len(
                    target.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                )
        return line <= line_count_cache[file_path]

    match_scores: list[float] = []
    validity_scores: list[float] = []

    for actual_evidence, expected in case_citations:
        actual_pairs = {
            (ev.file_path, ev.line)
            for ev in actual_evidence
            if ev.file_path and ev.line is not None
        }

        if actual_evidence:
            valid_count = sum(
                1 for ev in actual_evidence if _is_valid_file_line(ev.file_path, ev.line)
            )
            validity_scores.append(valid_count / len(actual_evidence))

        if expected:
            expected_pairs = {(c.file_path, c.line) for c in expected}
            matched = len(expected_pairs & actual_pairs)
            match_scores.append(matched / len(expected_pairs))

    return CitationEvaluationMetrics(
        citation_accuracy=round(sum(match_scores) / len(match_scores), 4) if match_scores else 1.0,
        valid_reference_rate=round(sum(validity_scores) / len(validity_scores), 4) if validity_scores else 1.0,
        evaluated_cases=len(case_citations),
    )
