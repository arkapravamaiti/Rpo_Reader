"""Shared FastAPI dependencies for RepoMind API routers."""

from __future__ import annotations

from fastapi import Request

from repomind.services import RepoMindService


def get_service(request: Request) -> RepoMindService:
    """Resolve the shared RepoMindService stored on FastAPI app state."""
    return request.app.state.service
