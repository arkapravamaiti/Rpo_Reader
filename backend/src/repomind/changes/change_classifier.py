"""Classify file, symbol, signature, and import changes between repository states."""

from __future__ import annotations

from collections.abc import Sequence

from repomind.contracts import (
    ClassifiedChanges,
    ExtractedSymbol,
    ParsedFileResult,
    ParseStatus,
    StoredFileRecord,
    SymbolChangeDetail,
)


class ChangeClassifier:
    """Identifies added, removed, and modified files, symbols, signatures, and imports."""

    def classify(
        self,
        *,
        previous_files: Sequence[StoredFileRecord],
        current_hash_by_path: dict[str, str],
        previous_symbols: Sequence[ExtractedSymbol],
        new_parsed_files: Sequence[ParsedFileResult],
        previous_parsed_by_path: dict[str, ParsedFileResult] | None = None,
    ) -> ClassifiedChanges:
        """Compare previous and current repository states to classify structural changes."""
        prev_hash_by_path = {f.path: f.content_hash for f in previous_files}
        prev_paths = set(prev_hash_by_path.keys())
        curr_paths = set(current_hash_by_path.keys())

        raw_added = sorted(curr_paths - prev_paths)
        raw_deleted = sorted(prev_paths - curr_paths)
        common = sorted(prev_paths & curr_paths)

        modified_files = [
            p for p in common if prev_hash_by_path[p] != current_hash_by_path[p]
        ]

        # Match renames when a deleted path and an added path share an identical content hash
        deleted_by_hash: dict[str, list[str]] = {}
        for p in raw_deleted:
            deleted_by_hash.setdefault(prev_hash_by_path[p], []).append(p)

        renamed_files: list[tuple[str, str]] = []
        matched_added: set[str] = set()
        matched_deleted: set[str] = set()
        for add_path in raw_added:
            h = current_hash_by_path[add_path]
            candidates = deleted_by_hash.get(h, [])
            while candidates:
                old_path = candidates.pop(0)
                if old_path not in matched_deleted:
                    renamed_files.append((old_path, add_path))
                    matched_added.add(add_path)
                    matched_deleted.add(old_path)
                    break

        added_files = [p for p in raw_added if p not in matched_added]
        deleted_files = [p for p in raw_deleted if p not in matched_deleted]

        changed_file_set = set(added_files) | set(modified_files) | set(deleted_files) | {
            new_p for _, new_p in renamed_files
        } | {old_p for old_p, _ in renamed_files}

        prev_syms_by_file: dict[str, dict[str, ExtractedSymbol]] = {}
        for sym in previous_symbols:
            if sym.file_path in changed_file_set:
                prev_syms_by_file.setdefault(sym.file_path, {})[sym.qualified_name] = sym

        new_syms_by_file: dict[str, dict[str, ExtractedSymbol]] = {}
        import_changes: list[str] = []

        for pf in new_parsed_files:
            if pf.file_path not in changed_file_set or pf.parse_status != ParseStatus.PARSED:
                continue
            new_syms_by_file[pf.file_path] = {s.qualified_name: s for s in pf.symbols}

            if previous_parsed_by_path and pf.file_path in previous_parsed_by_path:
                old_pf = previous_parsed_by_path[pf.file_path]
                old_imps = {(i.module or "", i.name, i.alias or "", i.level) for i in old_pf.imports}
                new_imps = {(i.module or "", i.name, i.alias or "", i.level) for i in pf.imports}
                if old_imps != new_imps:
                    import_changes.append(pf.file_path)
            elif pf.imports:
                import_changes.append(pf.file_path)

        symbol_changes: list[SymbolChangeDetail] = []
        for fpath in sorted(changed_file_set):
            old_map = prev_syms_by_file.get(fpath, {})
            new_map = new_syms_by_file.get(fpath, {})

            for qname in sorted(set(new_map.keys()) - set(old_map.keys())):
                sym = new_map[qname]
                symbol_changes.append(
                    SymbolChangeDetail(
                        qualified_name=sym.qualified_name,
                        file_path=fpath,
                        change_kind="added",
                        symbol_type=sym.symbol_type,
                        start_line=sym.start_line,
                        end_line=sym.end_line,
                    )
                )

            for qname in sorted(set(old_map.keys()) - set(new_map.keys())):
                sym = old_map[qname]
                symbol_changes.append(
                    SymbolChangeDetail(
                        qualified_name=sym.qualified_name,
                        file_path=fpath,
                        change_kind="removed",
                        symbol_type=sym.symbol_type,
                        start_line=sym.start_line,
                        end_line=sym.end_line,
                    )
                )

            for qname in sorted(set(old_map.keys()) & set(new_map.keys())):
                old_sym = old_map[qname]
                new_sym = new_map[qname]
                if old_sym.content_hash == new_sym.content_hash:
                    continue
                kind = (
                    "signature_modified"
                    if old_sym.signature != new_sym.signature
                    else "body_modified"
                )
                symbol_changes.append(
                    SymbolChangeDetail(
                        qualified_name=new_sym.qualified_name,
                        file_path=fpath,
                        change_kind=kind,
                        symbol_type=new_sym.symbol_type,
                        start_line=new_sym.start_line,
                        end_line=new_sym.end_line,
                    )
                )

        return ClassifiedChanges(
            added_files=added_files,
            modified_files=modified_files,
            deleted_files=deleted_files,
            renamed_files=renamed_files,
            symbol_changes=symbol_changes,
            import_changes=sorted(set(import_changes)),
        )
