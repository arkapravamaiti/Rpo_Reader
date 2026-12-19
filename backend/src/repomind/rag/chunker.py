"""Create symbol-level code chunks for FTS5 indexing and Graph RAG retrieval."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from repomind.contracts import (
    ParsedFileResult,
    ParseStatus,
    StoredFileRecord,
    SymbolType,
)
from repomind.storage.search_store import CodeChunkRecord

_MAX_CLASS_HEADER_LINES = 30
_MAX_MODULE_FALLBACK_LINES = 200


def _hash_text(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


class CodeChunker:
    """Builds function, method, and class-level code chunks from parsed Python files."""

    def build_chunks(
        self,
        *,
        snapshot_id: str,
        repo_root: Path,
        parsed_files: Sequence[ParsedFileResult],
        stored_files: Sequence[StoredFileRecord],
    ) -> list[CodeChunkRecord]:
        """Extract symbol-level chunks aligned to snapshot_id without duplicating method bodies."""
        root = Path(repo_root)
        file_id_by_path = {f.path: f.id for f in stored_files}
        chunks: list[CodeChunkRecord] = []

        for pf in parsed_files:
            if pf.parse_status != ParseStatus.PARSED:
                continue
            file_id = file_id_by_path.get(pf.file_path)
            if file_id is None:
                continue

            disk_path = root / Path(pf.file_path)
            try:
                source_lines = disk_path.read_text(encoding="utf-8-sig").splitlines()
            except (OSError, UnicodeDecodeError):
                continue

            if not source_lines:
                continue

            # Identify earliest child method line per class so class chunks capture header/fields/docstring
            first_child_start: dict[str, int] = {}
            for sym in pf.symbols:
                if sym.parent_qualified_name:
                    prev = first_child_start.get(sym.parent_qualified_name)
                    if prev is None or sym.start_line < prev:
                        first_child_start[sym.parent_qualified_name] = sym.start_line

            for sym in pf.symbols:
                start_idx = max(0, sym.start_line - 1)
                if sym.symbol_type == SymbolType.CLASS:
                    child_line = first_child_start.get(sym.qualified_name)
                    cap_end = (child_line - 1) if child_line and child_line > sym.start_line else sym.end_line
                    end_idx = min(sym.end_line, sym.start_line - 1 + _MAX_CLASS_HEADER_LINES, cap_end)
                    end_idx = max(start_idx + 1, end_idx)
                    end_line = end_idx
                else:
                    end_idx = min(len(source_lines), sym.end_line)
                    end_line = max(sym.start_line, end_idx)

                snippet = "\n".join(source_lines[start_idx:end_idx]).strip("\n")
                if not snippet:
                    snippet = sym.signature or sym.qualified_name

                chunks.append(
                    CodeChunkRecord(
                        id=f"chunk-{sym.id}",
                        snapshot_id=snapshot_id,
                        symbol_id=sym.id,
                        file_id=file_id,
                        qualified_name=sym.qualified_name,
                        file_path=pf.file_path,
                        start_line=sym.start_line,
                        end_line=end_line,
                        content=snippet,
                        content_hash=_hash_text(snippet),
                    )
                )

            if not pf.symbols:
                snippet = "\n".join(source_lines[:_MAX_MODULE_FALLBACK_LINES]).strip("\n")
                if snippet:
                    chunks.append(
                        CodeChunkRecord(
                            id=f"chunk-mod-{file_id}",
                            snapshot_id=snapshot_id,
                            symbol_id=None,
                            file_id=file_id,
                            qualified_name=pf.module_name,
                            file_path=pf.file_path,
                            start_line=1,
                            end_line=min(len(source_lines), _MAX_MODULE_FALLBACK_LINES),
                            content=snippet,
                            content_hash=_hash_text(snippet),
                        )
                    )

        return chunks
