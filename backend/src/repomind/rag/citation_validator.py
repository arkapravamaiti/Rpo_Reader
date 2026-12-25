"""Validate assistant citations strictly against indexed repository files and line bounds."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from repomind.contracts import ValidatedCitation


def validate_citations(
    raw_citations: Sequence[ValidatedCitation],
    *,
    repo_root: Path,
    indexed_paths: set[str],
    snapshot_id: str | None,
) -> list[ValidatedCitation]:
    """Verify every citation's file exists inside repo_root and line range is valid.

    Unverified citations are retained with ``verified=False`` so callers never
    render fabricated or out-of-range clickable source links.
    """
    root_resolved = repo_root.resolve()
    line_count_cache: dict[str, int] = {}
    validated: list[ValidatedCitation] = []
    seen: set[tuple[str, int, int, str]] = set()

    for item in raw_citations:
        norm_path = (item.file_path or "").replace("\\", "/").strip()
        if not norm_path:
            continue
        start_line = max(1, int(item.start_line or 1))
        end_line = max(start_line, int(item.end_line or start_line))
        dedup_key = (norm_path, start_line, end_line, item.symbol_name or "")
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        verified = False
        reason: str | None = None

        if norm_path not in indexed_paths:
            reason = "File is not present in the indexed repository inventory."
        else:
            if norm_path not in line_count_cache:
                candidate = (root_resolved / Path(norm_path)).resolve()
                if candidate.is_relative_to(root_resolved) and candidate.is_file():
                    try:
                        line_count_cache[norm_path] = len(
                            candidate.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                        )
                    except OSError:
                        line_count_cache[norm_path] = -1
                else:
                    line_count_cache[norm_path] = -1

            total_lines = line_count_cache[norm_path]
            if total_lines <= 0:
                reason = "Source file is unreadable or empty on disk."
            elif start_line > total_lines:
                reason = f"Cited line {start_line} exceeds file length ({total_lines})."
            else:
                if end_line > total_lines:
                    end_line = total_lines
                verified = True

        validated.append(
            item.model_copy(
                update={
                    "file_path": norm_path,
                    "start_line": start_line,
                    "end_line": end_line,
                    "snapshot_id": item.snapshot_id or snapshot_id,
                    "verified": verified,
                    "verification_note": reason,
                }
            )
        )

    return validated
