"""Centralized configuration and structured logging setup for RepoMind AI."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from repomind.exceptions import ConfigurationError


_PROJECT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env files."""

    model_config = SettingsConfigDict(
        env_prefix="REPOMIND_",
        env_file=(str(_PROJECT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RepoMind AI"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    data_dir: Path = Path("data")
    max_file_size_bytes: int = 1_048_576  # 1 MiB
    max_repo_size_bytes: int = 104_857_600  # 100 MiB
    max_files: int = 10_000
    context_token_budget: int = 4_000
    git_timeout_seconds: int = 10
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"

    default_excluded_dirs: tuple[str, ...] = (
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        ".eggs",
        "node_modules",
        "dist",
        "build",
    )

    default_excluded_extensions: tuple[str, ...] = (
        ".pyc",
        ".pyo",
        ".pyd",
        ".so",
        ".dll",
        ".dylib",
        ".exe",
        ".bin",
        ".o",
        ".a",
        ".lib",
        ".class",
        ".jar",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".tiff",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".whl",
        ".egg",
        ".mp3",
        ".mp4",
        ".mov",
        ".avi",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
    )

    secret_file_patterns: tuple[str, ...] = (
        ".env",
        ".env.*",
        "*.pem",
        "*.key",
        "*.p12",
        "*.pfx",
        "*.jks",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "*secret*",
        "*credentials*",
    )

    @field_validator("max_file_size_bytes", "max_repo_size_bytes", "max_files", "context_token_budget", "git_timeout_seconds")
    @classmethod
    def _validate_positive_int(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Configuration limit must be a positive integer.")
        return value

    def get_repositories_dir(self) -> Path:
        """Return the base directory holding all registered repository workspaces."""
        return self.data_dir / "repositories"

    def get_repository_workspace(self, repository_id: str) -> Path:
        """Return the isolated workspace directory for a specific repository."""
        return self.get_repositories_dir() / repository_id

    def get_repository_db_path(self, repository_id: str) -> Path:
        """Return the SQLite database file path for a specific repository."""
        return self.get_repository_workspace(repository_id) / "repomind.db"

    def get_catalog_db_path(self) -> Path:
        """Return the central SQLite database path used for repository registry lookups."""
        return self.data_dir / "repomind.db"


class _JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_data", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging for RepoMind with structured JSON output."""
    root_logger = logging.getLogger("repomind")
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(_JsonLogFormatter())
        root_logger.addHandler(handler)
    root_logger.propagate = False


def get_settings(**overrides: Any) -> Settings:
    """Load validated application settings, raising ConfigurationError on failure."""
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        raise ConfigurationError(
            "Invalid RepoMind configuration.",
            details={"errors": exc.errors()},
        ) from exc
