"""MCP tool schemas, Pydantic input validation, and RepoMindService dispatch."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from repomind.contracts import RelationshipType, SearchRequest
from repomind.exceptions import RepoMindError, RepositoryNotFoundError, SymbolNotFoundError
from repomind.services import RepoMindService


class _StrictMCPInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _RepoIdInput(_StrictMCPInput):
    repository_id: str = Field(..., min_length=1)


class _SearchCodeInput(_StrictMCPInput):
    repository_id: str = Field(..., min_length=1)
    query: str = Field(..., min_length=1)
    limit: int = Field(default=10, ge=1, le=50)
    token_budget: int | None = Field(default=None, ge=50, le=32_000)
    max_depth: int = Field(default=2, ge=1, le=5)


class _SymbolInput(_StrictMCPInput):
    symbol_id: str = Field(..., min_length=1)
    repository_id: str | None = None


class _DependenciesInput(_StrictMCPInput):
    symbol_id: str = Field(..., min_length=1)
    repository_id: str | None = None
    direction: Literal["incoming", "outgoing", "both"] = "both"
    relationship_types: list[RelationshipType] = Field(
        default_factory=lambda: [RelationshipType.CALLS]
    )


class _ImpactInput(_StrictMCPInput):
    symbol_id: str = Field(..., min_length=1)
    repository_id: str | None = None
    max_depth: int = Field(default=3, ge=1, le=6)
    relationship_types: list[RelationshipType] = Field(
        default_factory=lambda: [RelationshipType.CALLS]
    )
    direction: Literal["incoming", "outgoing", "both"] = "both"


class _ExecutionPathInput(_StrictMCPInput):
    repository_id: str = Field(..., min_length=1)
    start_symbol: str = Field(..., min_length=1)
    target_symbol: str = Field(..., min_length=1)
    max_depth: int = Field(default=8, ge=1, le=20)


class _ChangeContextInput(_StrictMCPInput):
    repository_id: str = Field(..., min_length=1)
    changed_paths: list[str] | None = None
    base_ref: str | None = None


class _GraphSnapshotInput(_StrictMCPInput):
    repository_id: str = Field(..., min_length=1)
    view: Literal["architecture", "full"] = "full"
    relationship_types: list[RelationshipType] | None = None
    include_unresolved: bool = True
    max_nodes: int = Field(default=250, ge=1, le=2000)


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Registered MCP tool definition."""

    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[BaseModel], dict[str, Any]]

    def to_mcp_descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_model.model_json_schema(),
        }


class MCPToolRegistry:
    """Read-only MCP tool adapter delegating exclusively to RepoMindService."""

    def __init__(self, service: RepoMindService) -> None:
        self.service = service
        self._tools: dict[str, ToolSpec] = {
            spec.name: spec for spec in self._build_specs()
        }

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP tool descriptors for tools/list."""
        return [spec.to_mcp_descriptor() for spec in self._tools.values()]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate arguments and invoke the named read-only RepoMind tool."""
        spec = self._tools.get(name)
        if spec is None:
            raise SymbolNotFoundError(
                f"Unknown MCP tool: '{name}'",
                details={"tool": name},
            )

        try:
            parsed = spec.input_model.model_validate(arguments or {})
        except ValidationError as exc:
            raise RepoMindError(
                f"Invalid arguments for MCP tool '{name}'.",
                code="INVALID_TOOL_ARGUMENTS",
                details={"errors": exc.errors()},
            ) from exc

        return spec.handler(parsed)

    def _resolve_repo_id(self, symbol_id: str, repository_id: str | None) -> str:
        if repository_id:
            return repository_id
        found = self.service.find_repository_for_symbol(symbol_id)
        if found:
            return found
        repos = self.service.list_repositories()
        if len(repos) == 1:
            return repos[0].id
        if not repos:
            raise RepositoryNotFoundError("No repositories are currently registered in RepoMind.")
        raise RepositoryNotFoundError(
            "Multiple repositories are registered; specify repository_id explicitly.",
            details={"symbol_id": symbol_id},
        )

    def _build_specs(self) -> list[ToolSpec]:
        return [
            *self._repo_and_search_specs(),
            *self._graph_and_impact_specs(),
            *self._change_and_status_specs(),
        ]

    def _repo_and_search_specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="get_repository_overview",
                description="Get architecture summary, module list, symbol counts, and active snapshot for a repository (read-only).",
                input_model=_RepoIdInput,
                handler=lambda p: self.service.get_repository_overview(p.repository_id).model_dump(mode="json"),
            ),
            ToolSpec(
                name="search_code",
                description="Search repository symbols using FTS5 and Graph RAG, returning ranked matches and a bounded EvidencePack (read-only).",
                input_model=_SearchCodeInput,
                handler=lambda p: self.service.search_code(
                    SearchRequest(
                        repository_id=p.repository_id,
                        query=p.query,
                        limit=p.limit,
                        token_budget=p.token_budget,
                        max_depth=p.max_depth,
                        include_explanation=False,
                    )
                ).model_dump(mode="json"),
            ),
        ]

    def _graph_and_impact_specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="get_function_details",
                description="Get metadata, signature, source location, and exact source lines for a function, method, or class (read-only).",
                input_model=_SymbolInput,
                handler=lambda p: self.service.get_symbol_details(
                    self._resolve_repo_id(p.symbol_id, p.repository_id),
                    p.symbol_id,
                ).model_dump(mode="json"),
            ),
            ToolSpec(
                name="get_function_dependencies",
                description="Get direct incoming callers, outgoing callees, and unresolved dependencies for a symbol (read-only).",
                input_model=_DependenciesInput,
                handler=lambda p: self.service.get_symbol_dependencies(
                    self._resolve_repo_id(p.symbol_id, p.repository_id),
                    p.symbol_id,
                    direction=p.direction,
                    relationship_types=p.relationship_types,
                ).model_dump(mode="json"),
            ),
            ToolSpec(
                name="get_impact_analysis",
                description="Compute Level 1-N dependency impact, related tests, and source evidence around a symbol (read-only).",
                input_model=_ImpactInput,
                handler=self._handle_impact,
            ),
            ToolSpec(
                name="get_execution_path",
                description="Find directed CALLS execution paths between a start symbol and a target symbol (read-only).",
                input_model=_ExecutionPathInput,
                handler=lambda p: self.service.get_execution_path(
                    p.repository_id,
                    p.start_symbol,
                    p.target_symbol,
                    max_depth=p.max_depth,
                ).model_dump(mode="json"),
            ),
            ToolSpec(
                name="get_related_tests",
                description="Find test functions with graph-verified references to a symbol or its direct callers (read-only).",
                input_model=_SymbolInput,
                handler=self._handle_related_tests,
            ),
            ToolSpec(
                name="get_graph_snapshot",
                description="Retrieve a filtered architecture or dependency graph snapshot (read-only).",
                input_model=_GraphSnapshotInput,
                handler=self._handle_graph_snapshot,
            ),
        ]

    def _change_and_status_specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="get_change_context",
                description="Retrieve changed files, changed symbols, affected callers, and related tests from Git/change history (read-only).",
                input_model=_ChangeContextInput,
                handler=lambda p: self.service.get_change_context(
                    p.repository_id,
                    changed_paths=p.changed_paths,
                    base_ref=p.base_ref,
                ).model_dump(mode="json"),
            ),
            ToolSpec(
                name="get_index_status",
                description="Check active snapshot ID, graph version, and freshness status (READY/INDEXING/STALE/FAILED) (read-only).",
                input_model=_RepoIdInput,
                handler=lambda p: self.service.get_index_status(p.repository_id).model_dump(mode="json"),
            ),
        ]

    def _handle_impact(self, p: _ImpactInput) -> dict[str, Any]:
        repo_id = self._resolve_repo_id(p.symbol_id, p.repository_id)
        impact = self.service.get_impact_analysis(
            repo_id,
            p.symbol_id,
            max_depth=p.max_depth,
            direction=p.direction,
            relationship_types=p.relationship_types,
        )
        details = self.service.get_symbol_details(repo_id, impact.root)
        payload = impact.model_dump(mode="json")
        # Normalize levels keys as strings ("1", "2", "3") matching Section 8 contract
        payload["levels"] = {str(k): v for k, v in payload["levels"].items()}
        payload["root_details"] = details.model_dump(mode="json")
        return payload

    def _handle_related_tests(self, p: _SymbolInput) -> dict[str, Any]:
        repo_id = self._resolve_repo_id(p.symbol_id, p.repository_id)
        status = self.service.get_index_status(repo_id)
        tests = self.service.get_related_tests(repo_id, p.symbol_id)
        return {
            "repository_id": repo_id,
            "symbol_id": p.symbol_id,
            "snapshot_id": status.active_snapshot.id if status.active_snapshot else None,
            "index_status": status.index_status.value,
            "tests": [t.model_dump(mode="json") for t in tests],
        }

    def _handle_graph_snapshot(self, p: _GraphSnapshotInput) -> dict[str, Any]:
        if p.view == "architecture":
            graph = self.service.get_architecture_graph(p.repository_id)
        else:
            graph = self.service.get_graph_snapshot(
                p.repository_id,
                relationship_types=p.relationship_types,
                include_unresolved=p.include_unresolved,
                max_nodes=p.max_nodes,
            )
        return graph.model_dump(mode="json")
