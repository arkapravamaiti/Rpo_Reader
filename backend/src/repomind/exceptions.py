"""Structured exception hierarchy for RepoMind AI."""

from __future__ import annotations

from typing import Any


class RepoMindError(Exception):
    """Base exception for all RepoMind domain and infrastructure errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "REPOMIND_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


class ConfigurationError(RepoMindError):
    """Raised when application settings are invalid or inconsistent."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="CONFIGURATION_ERROR", details=details)


class RepositoryError(RepoMindError):
    """Base exception for repository registration and validation errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "REPOSITORY_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)


class InvalidRepositoryPathError(RepositoryError):
    """Raised when a supplied repository path or archive does not exist or is invalid."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="INVALID_REPOSITORY_PATH", details=details)


class RepositoryNotFoundError(RepositoryError):
    """Raised when a requested repository ID cannot be found in storage."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="REPOSITORY_NOT_FOUND", details=details)


class RepositoryAlreadyExistsError(RepositoryError):
    """Raised when attempting to register a repository that already exists."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="REPOSITORY_ALREADY_EXISTS", details=details)


class PathTraversalError(RepositoryError):
    """Raised when a symlink, archive entry, or relative path escapes the repository boundary."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="PATH_TRAVERSAL", details=details)


class RepositoryLimitExceededError(RepositoryError):
    """Raised when repository file count or byte size exceeds configured safety limits."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="REPOSITORY_LIMIT_EXCEEDED", details=details)


class ScanError(RepoMindError):
    """Raised when repository scanning encounters an unrecoverable failure."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="SCAN_ERROR", details=details)


class StorageError(RepoMindError):
    """Raised when SQLite persistence or retrieval fails."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="STORAGE_ERROR", details=details)


class DatabaseMigrationError(StorageError):
    """Raised when SQLite schema initialization or migration fails."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, details=details)
        self.code = "DATABASE_MIGRATION_ERROR"


class SymbolNotFoundError(RepoMindError):
    """Raised when a requested symbol cannot be located in the active graph snapshot."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="SYMBOL_NOT_FOUND", details=details)
