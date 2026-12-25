"""Deterministic Phase 5 query intent classification and entity extraction."""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, Field


class QueryIntent(str, Enum):
    """Twelve structured engineering intents supported by RepoMind Phase 5."""

    GENERAL_CODE_QUESTION = "GENERAL_CODE_QUESTION"
    SYMBOL_EXPLANATION = "SYMBOL_EXPLANATION"
    FUNCTION_FLOW = "FUNCTION_FLOW"
    ARCHITECTURE_QUESTION = "ARCHITECTURE_QUESTION"
    DEPENDENCY_ANALYSIS = "DEPENDENCY_ANALYSIS"
    CHANGE_IMPACT = "CHANGE_IMPACT"
    BUG_INVESTIGATION = "BUG_INVESTIGATION"
    SECURITY_INVESTIGATION = "SECURITY_INVESTIGATION"
    DATABASE_FLOW = "DATABASE_FLOW"
    API_FLOW = "API_FLOW"
    SNAPSHOT_COMPARISON = "SNAPSHOT_COMPARISON"
    REPOSITORY_SUMMARY = "REPOSITORY_SUMMARY"


class ExtractedEntities(BaseModel):
    """Entities deterministically extracted from a developer query."""

    file_paths: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    api_terms: list[str] = Field(default_factory=list)
    database_terms: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)


class ClassifiedQuery(BaseModel):
    """Classified engineering query ready for hybrid retrieval and workflow dispatch."""

    intent: QueryIntent
    workflow: str
    entities: ExtractedEntities
    matched_rule: str


_FILE_PATH_RE = re.compile(r"\b[\w./-]+\.(?:py|pyi|ts|tsx|js|jsx|json|sql|md|ya?ml|toml|css|html)\b")
_DOTTED_SYM_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]+)+\b")
_API_PATH_RE = re.compile(r"(?:/api/[\w/{}-]+|/health\b)")
_LANG_KEYWORDS = ("python", "typescript", "javascript", "sql", "java", "go", "rust", "html", "css")
_FRAMEWORK_KEYWORDS = (
    "fastapi", "flask", "django", "react", "vite", "sqlalchemy", "sqlite",
    "networkx", "pydantic", "pytest", "gemini", "mcp",
)
_DB_KEYWORDS = ("database", "sqlite", "sql", "schema", "table", "migration", "fts5", "query", "conn", "cursor")


def _workflow_for_intent(intent: QueryIntent) -> str:
    return {
        QueryIntent.SYMBOL_EXPLANATION: "explain_code",
        QueryIntent.FUNCTION_FLOW: "trace_flow",
        QueryIntent.API_FLOW: "trace_flow",
        QueryIntent.DATABASE_FLOW: "trace_flow",
        QueryIntent.ARCHITECTURE_QUESTION: "architecture",
        QueryIntent.REPOSITORY_SUMMARY: "architecture",
        QueryIntent.BUG_INVESTIGATION: "bug_investigation",
        QueryIntent.CHANGE_IMPACT: "change_impact",
        QueryIntent.DEPENDENCY_ANALYSIS: "change_impact",
        QueryIntent.SECURITY_INVESTIGATION: "security_investigation",
        QueryIntent.SNAPSHOT_COMPARISON: "snapshot_comparison",
        QueryIntent.GENERAL_CODE_QUESTION: "general",
    }[intent]


def classify_query(query: str, *, workflow_override: str | None = None) -> ClassifiedQuery:
    """Deterministically classify a user question into one of 12 Phase 5 intents."""
    q = query.strip()
    lower = q.lower()

    file_paths = list(dict.fromkeys(_FILE_PATH_RE.findall(q)))
    symbols = [s for s in dict.fromkeys(_DOTTED_SYM_RE.findall(q)) if s not in file_paths]
    api_terms = list(dict.fromkeys(_API_PATH_RE.findall(q)))
    database_terms = [kw for kw in _DB_KEYWORDS if kw in lower]
    languages = [kw for kw in _LANG_KEYWORDS if re.search(rf"\b{re.escape(kw)}\b", lower)]
    frameworks = [kw for kw in _FRAMEWORK_KEYWORDS if kw in lower]

    entities = ExtractedEntities(
        file_paths=file_paths,
        symbols=symbols,
        api_terms=api_terms,
        database_terms=database_terms,
        languages=languages,
        frameworks=frameworks,
    )

    if workflow_override:
        override_map = {
            "explain_code": QueryIntent.SYMBOL_EXPLANATION,
            "trace_flow": QueryIntent.FUNCTION_FLOW,
            "architecture": QueryIntent.ARCHITECTURE_QUESTION,
            "bug_investigation": QueryIntent.BUG_INVESTIGATION,
            "change_impact": QueryIntent.CHANGE_IMPACT,
            "security_investigation": QueryIntent.SECURITY_INVESTIGATION,
            "snapshot_comparison": QueryIntent.SNAPSHOT_COMPARISON,
        }
        if workflow_override in override_map:
            intent = override_map[workflow_override]
            return ClassifiedQuery(
                intent=intent,
                workflow=workflow_override,
                entities=entities,
                matched_rule=f"explicit_workflow:{workflow_override}",
            )

    rules: list[tuple[QueryIntent, str, tuple[str, ...]]] = [
        (QueryIntent.SNAPSHOT_COMPARISON, "snapshot_diff", ("compare snapshot", "between snapshot", "snapshot diff", "two snapshots", "changed between", "previous snapshot")),
        (QueryIntent.SECURITY_INVESTIGATION, "security", ("security", "auth", "authentication", "authorization", "secret", "vulnerability", "injection", "traversal", "deserializ", "xss", "csrf", "token leak")),
        (QueryIntent.BUG_INVESTIGATION, "bug", ("bug", "root cause", "error", "exception", "crash", "fail", "broken", "why does", "debug", "issue with", "cycle", "deadlock")),
        (QueryIntent.CHANGE_IMPACT, "impact", ("if i modify", "if i change", "what breaks", "what could break", "blast radius", "impact", "affect", "affected by", "modifying")),
        (QueryIntent.DATABASE_FLOW, "database", ("database", "sqlite", "schema", "table", "migration", "fts5", "db connectivity", "persistence", "stored")),
        (QueryIntent.API_FLOW, "api", ("endpoint", "route", "api call", "request flow", "http", "fastapi", "middleware", "frontend and backend", "/api/")),
        (QueryIntent.FUNCTION_FLOW, "flow", ("execution path", "trace", "flow", "call path", "step by step", "how does", "what happens when", "internally")),
        (QueryIntent.DEPENDENCY_ANALYSIS, "dependency", ("depend", "depends on", "dependents", "caller", "callee", "imported by", "imports", "circular")),
        (QueryIntent.ARCHITECTURE_QUESTION, "architecture", ("architecture", "system design", "module structure", "components", "high level", "layer")),
        (QueryIntent.REPOSITORY_SUMMARY, "summary", ("what does this project", "what does this repo", "summarize", "overview", "about this repo", "purpose of this")),
        (QueryIntent.SYMBOL_EXPLANATION, "symbol", ("explain ", "what does ", "describe ", "docstring", "signature", "parameters", "inputs and outputs")),
    ]

    for intent, rule_name, phrases in rules:
        if any(phrase in lower for phrase in phrases):
            return ClassifiedQuery(
                intent=intent,
                workflow=_workflow_for_intent(intent),
                entities=entities,
                matched_rule=rule_name,
            )

    if file_paths or symbols:
        return ClassifiedQuery(
            intent=QueryIntent.SYMBOL_EXPLANATION,
            workflow="explain_code",
            entities=entities,
            matched_rule="entity_presence",
        )

    return ClassifiedQuery(
        intent=QueryIntent.GENERAL_CODE_QUESTION,
        workflow="general",
        entities=entities,
        matched_rule="default",
    )
