"""Safe file filtering, .gitignore matching, secret exclusion, and binary detection."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from repomind.config import Settings

_BINARY_SNIFF_BYTES = 8192
_CONTROL_FILENAME_CHARS = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True, slots=True)
class _GitignoreRule:
    """Compiled rule from a single .gitignore line."""

    base_rel_dir: str  # POSIX relative dir of the .gitignore ("" for repo root)
    negated: bool
    dir_only: bool
    anchored: bool
    regex: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class FilterDecision:
    """Result of evaluating whether a file or directory is eligible for scanning."""

    included: bool
    reason: str | None = None
    is_binary: bool = False


def _gitignore_pattern_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a gitignore glob pattern into a compiled regular expression."""
    i = 0
    n = len(pattern)
    parts: list[str] = ["^"]

    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                # Double star '**'
                if i + 2 < n and pattern[i + 2] == "/":
                    parts.append("(?:.*/)?")
                    i += 3
                    continue
                parts.append(".*")
                i += 2
                continue
            parts.append("[^/]*")
            i += 1
        elif ch == "?":
            parts.append("[^/]")
            i += 1
        elif ch == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                parts.append(re.escape(ch))
                i += 1
            else:
                char_class = pattern[i + 1 : j]
                if char_class.startswith("!"):
                    char_class = "^" + char_class[1:]
                parts.append(f"[{char_class}]")
                i = j + 1
        else:
            parts.append(re.escape(ch))
            i += 1

    parts.append("$")
    return re.compile("".join(parts))


def _parse_gitignore_file(gitignore_path: Path, base_rel_dir: str) -> list[_GitignoreRule]:
    """Parse a .gitignore file into ordered rules without modifying anything on disk."""
    try:
        raw_lines = gitignore_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    rules: list[_GitignoreRule] = []
    for raw_line in raw_lines:
        line = raw_line.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        # Handle trailing unescaped spaces
        while line.endswith(" ") and not line.endswith("\\ "):
            line = line[:-1]
        line = line.replace("\\ ", " ")
        if not line:
            continue

        negated = False
        if line.startswith("!"):
            negated = True
            line = line[1:]
        elif line.startswith("\\!") or line.startswith("\\#"):
            line = line[1:]

        if not line:
            continue

        dir_only = line.endswith("/")
        if dir_only:
            line = line.rstrip("/")
        if not line:
            continue

        anchored = "/" in line
        if line.startswith("/"):
            line = line[1:]
            anchored = True

        regex = _gitignore_pattern_to_regex(line)
        rules.append(
            _GitignoreRule(
                base_rel_dir=base_rel_dir,
                negated=negated,
                dir_only=dir_only,
                anchored=anchored,
                regex=regex,
            )
        )
    return rules


def _has_invalid_filename(name: str) -> bool:
    """Return True if a filename contains surrogates, control characters, or empty/dot segments."""
    if not name or name in {".", ".."}:
        return True
    if _CONTROL_FILENAME_CHARS.search(name):
        return True
    try:
        name.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return True
    return False


def is_binary_file(file_path: Path) -> bool:
    """Detect whether a file is binary by inspecting its initial bytes."""
    try:
        with file_path.open("rb") as handle:
            chunk = handle.read(_BINARY_SNIFF_BYTES)
    except OSError:
        return True

    if not chunk:
        return False
    if b"\x00" in chunk:
        return True

    # Heuristic: high proportion of non-printable bytes outside whitespace
    text_bytes = bytearray({7, 8, 9, 10, 12, 13, 27} | set(range(0x20, 0x100)) - {0x7F})
    non_text = chunk.translate(None, text_bytes)
    return (len(non_text) / len(chunk)) > 0.30


class FileFilter:
    """Evaluates directories and files against RepoMind safety rules and .gitignore files."""

    def __init__(self, repo_root: Path, settings: Settings) -> None:
        self.repo_root = repo_root.resolve()
        self.settings = settings
        self._excluded_dirs = {d.lower() for d in settings.default_excluded_dirs}
        self._excluded_extensions = {e.lower() for e in settings.default_excluded_extensions}
        self._secret_patterns = tuple(p.lower() for p in settings.secret_file_patterns)
        self._gitignore_cache: dict[str, list[_GitignoreRule]] = {}

    def load_gitignore_for_dir(self, dir_path: Path, rel_dir: str) -> list[_GitignoreRule]:
        """Load and cache .gitignore rules for a directory (POSIX rel_dir, '' for root)."""
        if rel_dir in self._gitignore_cache:
            return self._gitignore_cache[rel_dir]
        gitignore_path = dir_path / ".gitignore"
        if gitignore_path.is_file() and not gitignore_path.is_symlink():
            rules = _parse_gitignore_file(gitignore_path, rel_dir)
        else:
            rules = []
        self._gitignore_cache[rel_dir] = rules
        return rules

    def _collect_rules_for_path(self, rel_posix: str) -> list[_GitignoreRule]:
        """Return ordered .gitignore rules from repo root down to the parent of rel_posix."""
        parts = PurePosixPath(rel_posix).parts[:-1]
        ordered: list[_GitignoreRule] = []
        if "" in self._gitignore_cache:
            ordered.extend(self._gitignore_cache[""])
        current = ""
        for part in parts:
            current = f"{current}/{part}" if current else part
            if current in self._gitignore_cache:
                ordered.extend(self._gitignore_cache[current])
        return ordered

    def _matches_gitignore(self, rel_posix: str, is_dir: bool) -> bool:
        """Evaluate collected .gitignore rules in order; last matching rule wins."""
        matched_ignored = False
        for rule in self._collect_rules_for_path(rel_posix):
            if rule.dir_only and not is_dir:
                continue

            if rule.base_rel_dir:
                prefix = f"{rule.base_rel_dir}/"
                if not rel_posix.startswith(prefix):
                    continue
                rel_to_rule = rel_posix[len(prefix) :]
            else:
                rel_to_rule = rel_posix

            target = rel_to_rule if rule.anchored else PurePosixPath(rel_to_rule).name
            if rule.regex.match(target):
                matched_ignored = not rule.negated
        return matched_ignored

    def _is_within_repo(self, path: Path) -> bool:
        """Return True only if path resolves inside the repository root."""
        try:
            resolved = path.resolve()
        except OSError:
            return False
        return resolved.is_relative_to(self.repo_root)

    def evaluate_directory(self, dir_path: Path, rel_posix: str) -> FilterDecision:
        """Determine whether a directory should be traversed."""
        name = dir_path.name
        if _has_invalid_filename(name):
            return FilterDecision(included=False, reason="invalid_filename")

        if dir_path.is_symlink():
            return FilterDecision(included=False, reason="symlink_directory")

        if not self._is_within_repo(dir_path):
            return FilterDecision(included=False, reason="symlink_escape")

        if name.lower() in self._excluded_dirs:
            return FilterDecision(included=False, reason="excluded_directory")

        if self._matches_gitignore(rel_posix, is_dir=True):
            return FilterDecision(included=False, reason="gitignored")

        return FilterDecision(included=True)

    def evaluate_file(self, file_path: Path, rel_posix: str, size_bytes: int) -> FilterDecision:
        """Determine whether a file should be included in the scanned inventory."""
        name = file_path.name
        if _has_invalid_filename(name):
            return FilterDecision(included=False, reason="invalid_filename")

        if file_path.is_symlink():
            if not self._is_within_repo(file_path):
                return FilterDecision(included=False, reason="symlink_escape")
            return FilterDecision(included=False, reason="symlink_file")

        if not self._is_within_repo(file_path):
            return FilterDecision(included=False, reason="symlink_escape")

        lower_name = name.lower()
        for pattern in self._secret_patterns:
            if fnmatch.fnmatch(lower_name, pattern):
                return FilterDecision(included=False, reason="secret_file")

        suffix = file_path.suffix.lower()
        if suffix in self._excluded_extensions:
            return FilterDecision(included=False, reason="excluded_extension", is_binary=True)

        if self._matches_gitignore(rel_posix, is_dir=False):
            return FilterDecision(included=False, reason="gitignored")

        if size_bytes > self.settings.max_file_size_bytes:
            return FilterDecision(included=False, reason="file_too_large")

        if is_binary_file(file_path):
            return FilterDecision(included=False, reason="binary_content", is_binary=True)

        return FilterDecision(included=True)
