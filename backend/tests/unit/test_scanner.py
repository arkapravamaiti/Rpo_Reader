"""Unit and Batch 1 acceptance tests for configuration, filtering, scanning, and SQLite persistence."""

from __future__ import annotations

import os
import subprocess
import zipfile
from pathlib import Path

import pytest

from repomind.config import get_settings
from repomind.contracts import IndexStatus, ParseStatus
from repomind.exceptions import (
    ConfigurationError,
    InvalidRepositoryPathError,
    PathTraversalError,
    RepositoryLimitExceededError,
    RepositoryNotFoundError,
)
from repomind.ingestion.file_filter import FileFilter
from repomind.ingestion.repository import RepositoryManager
from repomind.ingestion.scanner import RepositoryScanner, compute_sha256

EMPTY_SHA256 = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _write_bytes(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_invalid_configuration_fails_clearly(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        get_settings(data_dir=tmp_path, max_file_size_bytes=0)

    with pytest.raises(ConfigurationError):
        get_settings(data_dir=tmp_path, max_files=-5)


def test_scanner_fixture_inventory_and_exclusions(tmp_path: Path) -> None:
    repo = tmp_path / "sample_repo"
    repo.mkdir()

    # Nested Python files and identical content files
    _write_text(repo / "app.py", "def main():\n    return 1\n")
    _write_text(repo / "billing" / "calculator.py", "def add(a, b):\n    return a + b\n")
    _write_text(repo / "billing" / "nested" / "helper.py", "def add(a, b):\n    return a + b\n")
    _write_text(repo / "empty.py", "")
    _write_text(repo / "README.md", "# Sample Repo\n")

    # Ignored directories
    _write_text(repo / ".git" / "config", "[core]\n")
    _write_text(repo / "__pycache__" / "app.cpython-314.pyc", "fake")
    _write_text(repo / ".venv" / "lib" / "site.py", "x = 1\n")
    _write_text(repo / "node_modules" / "pkg" / "index.js", "module.exports = {};\n")

    # Binary files (by extension and by null-byte content even with .py suffix)
    _write_bytes(repo / "logo.png", b"\x89PNG\r\n\x1a\n\x00\x00")
    _write_bytes(repo / "disguised_binary.py", b"print('hi')\x00\x00\x01\x02")

    # Secret files
    _write_text(repo / ".env", "GEMINI_API_KEY=secret\n")
    _write_text(repo / "certs" / "server.pem", "PRIVATE KEY")
    _write_text(repo / "db_credentials.json", "{}")

    # .gitignore rules (root + nested + negation)
    _write_text(
        repo / ".gitignore",
        "*.log\nignored_dir/\n!important.log\n",
    )
    _write_text(repo / "debug.log", "ignored log\n")
    _write_text(repo / "important.log", "keep this log\n")
    _write_text(repo / "ignored_dir" / "skip.py", "x = 1\n")
    _write_text(repo / "billing" / ".gitignore", "local_tmp.py\n")
    _write_text(repo / "billing" / "local_tmp.py", "tmp = 1\n")

    # Record original mtimes to verify scan does not modify repository files
    before_mtimes = {
        p: p.stat().st_mtime_ns for p in repo.rglob("*") if p.is_file()
    }

    settings = get_settings(data_dir=tmp_path / "data")
    scanner = RepositoryScanner(settings)
    inventory = scanner.scan("sample-repo", repo)

    paths = [item.path for item in inventory.eligible_files]
    assert paths == [
        ".gitignore",
        "README.md",
        "app.py",
        "billing/.gitignore",
        "billing/calculator.py",
        "billing/nested/helper.py",
        "empty.py",
        "important.log",
    ]

    by_path = {item.path: item for item in inventory.eligible_files}
    assert by_path["app.py"].language == "python"
    assert by_path["app.py"].processable is True
    assert by_path["README.md"].language == "other"
    assert by_path["README.md"].processable is False
    assert by_path["empty.py"].size == 0
    assert by_path["empty.py"].content_hash == EMPTY_SHA256
    assert by_path["empty.py"].processable is True

    # Identical content produces identical hashes
    assert by_path["billing/calculator.py"].content_hash == by_path["billing/nested/helper.py"].content_hash
    assert by_path["billing/calculator.py"].content_hash == compute_sha256(repo / "billing" / "calculator.py")

    # Verify excluded items never entered eligible_files
    for forbidden in (
        ".git/config",
        "__pycache__/app.cpython-314.pyc",
        ".venv/lib/site.py",
        "node_modules/pkg/index.js",
        "logo.png",
        "disguised_binary.py",
        ".env",
        "certs/server.pem",
        "db_credentials.json",
        "debug.log",
        "ignored_dir/skip.py",
        "billing/local_tmp.py",
    ):
        assert forbidden not in by_path

    # Verify repository files were untouched
    after_mtimes = {
        p: p.stat().st_mtime_ns for p in repo.rglob("*") if p.is_file()
    }
    assert before_mtimes == after_mtimes


def test_scanner_skips_oversized_files_and_enforces_repo_limits(tmp_path: Path) -> None:
    repo = tmp_path / "limits_repo"
    _write_text(repo / "small.py", "x = 1\n")
    _write_text(repo / "large.py", "x = '" + ("a" * 500) + "'\n")

    settings = get_settings(
        data_dir=tmp_path / "data",
        max_file_size_bytes=100,
    )
    scanner = RepositoryScanner(settings)
    inventory = scanner.scan("limits-repo", repo)
    assert [f.path for f in inventory.eligible_files] == ["small.py"]
    assert inventory.skipped_count == 1

    # Exceeding max_files raises RepositoryLimitExceededError
    _write_text(repo / "another.py", "y = 2\n")
    strict_settings = get_settings(data_dir=tmp_path / "data", max_files=1)
    with pytest.raises(RepositoryLimitExceededError):
        RepositoryScanner(strict_settings).scan("limits-repo", repo)

    # Exceeding max_repo_size_bytes raises RepositoryLimitExceededError
    size_limited = get_settings(data_dir=tmp_path / "data", max_repo_size_bytes=5)
    with pytest.raises(RepositoryLimitExceededError):
        RepositoryScanner(size_limited).scan("limits-repo", repo)


def test_file_filter_blocks_symlink_escape_and_invalid_filenames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside_secret = _write_text(tmp_path / "outside.py", "SECRET = 'nope'\n")
    repo = tmp_path / "filter_repo"
    _write_text(repo / "main.py", "print('ok')\n")
    fake_link = _write_text(repo / "escape.py", "placeholder\n")

    settings = get_settings(data_dir=tmp_path / "data")
    file_filter = FileFilter(repo, settings)

    # Invalid filename (control char) is rejected cleanly
    invalid_decision = file_filter.evaluate_file(repo / "bad\x00name.py", "bad\x00name.py", 10)
    assert invalid_decision.included is False
    assert invalid_decision.reason == "invalid_filename"

    # Simulated symlink resolving outside repo root is blocked as symlink_escape
    original_resolve = Path.resolve

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == fake_link:
            return outside_secret.resolve()
        return original_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "is_symlink", lambda self: self == fake_link)
    monkeypatch.setattr(Path, "resolve", fake_resolve)

    escape_decision = file_filter.evaluate_file(fake_link, "escape.py", 10)
    assert escape_decision.included is False
    assert escape_decision.reason == "symlink_escape"

    dir_escape = file_filter.evaluate_directory(fake_link, "escape_dir")
    assert dir_escape.included is False
    assert dir_escape.reason == "symlink_directory"


def test_scanner_rejects_symlink_escape_when_supported(tmp_path: Path) -> None:
    outside_secret = _write_text(tmp_path / "outside.py", "SECRET = 'nope'\n")
    repo = tmp_path / "symlink_repo"
    _write_text(repo / "main.py", "print('ok')\n")

    link_path = repo / "escape.py"
    try:
        os.symlink(outside_secret, link_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires elevated privileges on this Windows environment")

    settings = get_settings(data_dir=tmp_path / "data")
    inventory = RepositoryScanner(settings).scan("symlink-repo", repo)
    assert [f.path for f in inventory.eligible_files] == ["main.py"]


def test_zip_slip_prevention_and_valid_zip_registration(tmp_path: Path) -> None:
    settings = get_settings(data_dir=tmp_path / "data")
    manager = RepositoryManager(settings)

    malicious_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(malicious_zip, "w") as zf:
        zf.writestr("../../outside.py", "print('pwned')\n")

    with pytest.raises(PathTraversalError):
        manager.register_zip_repository(malicious_zip)

    valid_zip = tmp_path / "good_project.zip"
    with zipfile.ZipFile(valid_zip, "w") as zf:
        zf.writestr("src/mod.py", "def greet():\n    return 'hello'\n")
        zf.writestr("README.md", "# Good Project\n")

    repo = manager.register_zip_repository(valid_zip)
    _, stored = manager.scan_and_save_inventory(repo.id)
    assert [item.path for item in stored] == ["README.md", "src/mod.py"]


def test_register_invalid_path_raises(tmp_path: Path) -> None:
    settings = get_settings(data_dir=tmp_path / "data")
    manager = RepositoryManager(settings)
    with pytest.raises(InvalidRepositoryPathError):
        manager.register_local_repository(tmp_path / "does_not_exist")
    with pytest.raises(RepositoryNotFoundError):
        manager.get_repository("nonexistent-id")


def test_batch1_persistence_survives_restart_and_syncs_changes(tmp_path: Path) -> None:
    """Batch 1 acceptance test: register, scan, persist to SQLite, restart, and retrieve identical inventory."""
    repo_dir = tmp_path / "billing_service"
    _write_text(repo_dir / "billing" / "__init__.py", "")
    _write_text(
        repo_dir / "billing" / "calculator.py",
        "def calculate_total(price: float) -> float:\n    return price * 1.18\n",
    )
    _write_text(
        repo_dir / "tests" / "test_calculator.py",
        "from billing.calculator import calculate_total\n",
    )

    # Initialize a real Git repo to verify git_root and commit_sha detection
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "RepoMind Dev"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(repo_dir), check=True, capture_output=True)

    settings = get_settings(data_dir=tmp_path / "repomind_data")

    # Session 1: register, scan, and save to SQLite
    manager_1 = RepositoryManager(settings)
    registered = manager_1.register_local_repository(repo_dir)
    assert registered.index_status == IndexStatus.PENDING
    assert registered.commit_sha is not None and len(registered.commit_sha) == 40

    inventory_1, stored_1 = manager_1.scan_and_save_inventory(registered.id)
    assert len(inventory_1.eligible_files) == 3
    assert len(stored_1) == 3

    # Simulate complete application restart with fresh Settings & RepositoryManager
    restarted_settings = get_settings(data_dir=tmp_path / "repomind_data")
    manager_2 = RepositoryManager(restarted_settings)

    repos = manager_2.list_repositories()
    assert len(repos) == 1
    assert repos[0].id == registered.id
    assert repos[0].commit_sha == registered.commit_sha

    retrieved_repo = manager_2.get_repository(registered.id)
    assert retrieved_repo.name == "billing_service"
    assert Path(retrieved_repo.root_path) == repo_dir.resolve()

    retrieved_inventory = manager_2.get_file_inventory(registered.id)
    assert [(f.path, f.content_hash, f.language, f.size, f.processable, f.parse_status) for f in retrieved_inventory] == [
        (f.path, f.content_hash, f.language, f.size, f.processable, ParseStatus.PENDING) for f in stored_1
    ]

    # Re-scanning unchanged repository produces zero duplicate rows
    _, stored_again = manager_2.scan_and_save_inventory(registered.id)
    assert len(stored_again) == 3
    assert [f.id for f in stored_again] == [f.id for f in retrieved_inventory]

    # Removing a file and adding another updates SQLite inventory cleanly
    (repo_dir / "billing" / "__init__.py").unlink()
    _write_text(repo_dir / "billing" / "invoice.py", "def create_invoice():\n    pass\n")
    _, stored_updated = manager_2.scan_and_save_inventory(registered.id)
    assert [f.path for f in stored_updated] == [
        "billing/calculator.py",
        "billing/invoice.py",
        "tests/test_calculator.py",
    ]
