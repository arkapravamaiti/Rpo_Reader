"""FastAPI application factory, health check, CORS, and consistent error handlers."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from repomind import __version__
from repomind.api import assistant, changes, evaluation, graph, impact, repositories, search, system
from repomind.config import Settings, configure_logging, get_settings
from repomind.contracts import ErrorResponse
from repomind.exceptions import (
    ConfigurationError,
    InvalidRepositoryPathError,
    PathTraversalError,
    RepoMindError,
    RepositoryAlreadyExistsError,
    RepositoryLimitExceededError,
    RepositoryNotFoundError,
    SymbolNotFoundError,
)
from repomind.services import RepoMindService


def _status_code_for_error(exc: RepoMindError) -> int:
    if isinstance(exc, (RepositoryNotFoundError, SymbolNotFoundError)):
        return status.HTTP_404_NOT_FOUND
    if isinstance(exc, PathTraversalError):
        return status.HTTP_403_FORBIDDEN
    if isinstance(exc, (InvalidRepositoryPathError, ConfigurationError)):
        return status.HTTP_400_BAD_REQUEST
    if isinstance(exc, RepositoryAlreadyExistsError):
        return status.HTTP_409_CONFLICT
    if isinstance(exc, RepositoryLimitExceededError):
        return status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    return status.HTTP_500_INTERNAL_SERVER_ERROR


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the RepoMind FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    application = FastAPI(
        title=resolved_settings.app_name,
        version=__version__,
        description="Local-first, Graph RAG code intelligence API",
    )
    application.state.settings = resolved_settings
    application.state.service = RepoMindService(resolved_settings)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    @application.exception_handler(RepoMindError)
    async def handle_repomind_error(_request: Request, exc: RepoMindError) -> JSONResponse:
        envelope = ErrorResponse(
            error_code=exc.code,
            message=exc.message,
            repository_id=exc.details.get("repository_id"),
            snapshot_id=exc.details.get("snapshot_id"),
            details=exc.details,
        )
        return JSONResponse(
            status_code=_status_code_for_error(exc),
            content=envelope.model_dump(mode="json"),
        )

    @application.get("/health", tags=["health"])
    def health_check() -> dict[str, object]:
        return {
            "status": "ok",
            "app": resolved_settings.app_name,
            "version": __version__,
            "gemini_enabled": application.state.service.gemini.is_configured,
            "gemini_model": application.state.service.gemini.model if application.state.service.gemini.is_configured else None,
        }

    application.include_router(repositories.router)
    application.include_router(graph.router)
    application.include_router(search.router)
    application.include_router(changes.router)
    application.include_router(evaluation.router)
    application.include_router(assistant.router)
    application.include_router(impact.router)
    application.include_router(system.router)

    # Serve built React dashboard when available (single-port production/demo experience)
    frontend_dist = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    assets_dir = frontend_dist / "assets"
    index_html = frontend_dist / "index.html"
    if assets_dir.is_dir() and index_html.is_file():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        @application.get("/", include_in_schema=False)
        def serve_spa() -> FileResponse:
            return FileResponse(str(index_html))

    return application


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)
