"""Inspect Git status and unified diff hunks to confirm actual file modifications."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from repomind.contracts import GitFileChange

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _run_git(args: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


class GitDiffInspector:
    """Read-only Git inspector returning modified, added, deleted, renamed, and untracked files."""

    def __init__(self, timeout_seconds: int = 10) -> None:
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def is_git_repository(repo_root: Path, timeout_seconds: int = 10) -> bool:
        """Return True if repo_root sits inside a Git working tree."""
        res = _run_git(["rev-parse", "--is-inside-work-tree"], repo_root, timeout_seconds)
        return bool(res and res.returncode == 0 and res.stdout.strip() == "true")

    def get_changed_files(
        self,
        repo_root: Path,
        *,
        base_ref: str | None = None,
    ) -> list[GitFileChange]:
        """Return changed files from working tree status and optional base_ref diff."""
        root = Path(repo_root).resolve()
        if not self.is_git_repository(root, self.timeout_seconds):
            return []

        changes_by_path: dict[str, GitFileChange] = {}

        if base_ref:
            diff_res = _run_git(
                ["diff", "--name-status", "-z", base_ref],
                root,
                self.timeout_seconds,
            )
            if diff_res and diff_res.returncode == 0:
                self._parse_name_status_z(diff_res.stdout, changes_by_path)

        status_res = _run_git(
            ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
            root,
            self.timeout_seconds,
        )
        if status_res and status_res.returncode == 0:
            self._parse_status_z(status_res.stdout, changes_by_path)

        # Attach line hunk ranges for modified files
        hunk_args = ["diff", "--unified=0", "--no-color"]
        if base_ref:
            hunk_args.append(base_ref)
        hunk_res = _run_git(hunk_args, root, self.timeout_seconds)
        if hunk_res and hunk_res.returncode == 0:
            hunks_by_file = self._parse_unified_hunks(hunk_res.stdout)
            for rel_path, ranges in hunks_by_file.items():
                if rel_path in changes_by_path:
                    changes_by_path[rel_path].changed_lines = ranges

        return sorted(changes_by_path.values(), key=lambda c: c.path)

    @staticmethod
    def _parse_status_z(output: str, out: dict[str, GitFileChange]) -> None:
        tokens = output.split("\0")
        i = 0
        while i < len(tokens):
            entry = tokens[i]
            if not entry or len(entry) < 3:
                i += 1
                continue
            code = entry[:2]
            path = entry[3:].replace("\\", "/")
            if code[0] == "R" or code[1] == "R":
                old_path = tokens[i + 1].replace("\\", "/") if i + 1 < len(tokens) else None
                out[path] = GitFileChange(path=path, status="renamed", old_path=old_path)
                i += 2
                continue
            if code == "??":
                out[path] = GitFileChange(path=path, status="untracked")
            elif "D" in code:
                out[path] = GitFileChange(path=path, status="deleted")
            elif "A" in code:
                out[path] = GitFileChange(path=path, status="added")
            else:
                out[path] = GitFileChange(path=path, status="modified")
            i += 1

    @staticmethod
    def _parse_name_status_z(output: str, out: dict[str, GitFileChange]) -> None:
        tokens = output.split("\0")
        i = 0
        while i < len(tokens):
            status_code = tokens[i]
            if not status_code:
                i += 1
                continue
            if status_code.startswith("R") and i + 2 < len(tokens):
                old_path = tokens[i + 1].replace("\\", "/")
                new_path = tokens[i + 2].replace("\\", "/")
                out[new_path] = GitFileChange(path=new_path, status="renamed", old_path=old_path)
                i += 3
                continue
            if i + 1 < len(tokens):
                path = tokens[i + 1].replace("\\", "/")
                if status_code.startswith("D"):
                    out[path] = GitFileChange(path=path, status="deleted")
                elif status_code.startswith("A"):
                    out[path] = GitFileChange(path=path, status="added")
                else:
                    out[path] = GitFileChange(path=path, status="modified")
                i += 2
                continue
            i += 1

    @staticmethod
    def _parse_unified_hunks(diff_text: str) -> dict[str, list[tuple[int, int]]]:
        hunks: dict[str, list[tuple[int, int]]] = {}
        current_file: str | None = None
        for line in diff_text.splitlines():
            if line.startswith("+++ b/"):
                current_file = line[6:].replace("\\", "/")
                hunks.setdefault(current_file, [])
            elif line.startswith("+++ /dev/null"):
                current_file = None
            elif current_file is not None and line.startswith("@@ "):
                match = _HUNK_RE.match(line)
                if match:
                    start = int(match.group(1))
                    count = int(match.group(2)) if match.group(2) is not None else 1
                    end = start + max(1, count) - 1
                    hunks[current_file].append((start, end))
        return hunks
