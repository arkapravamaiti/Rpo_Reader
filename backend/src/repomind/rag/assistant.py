"""Repository AI Assistant combining deterministic graph/hygiene audits, Graph RAG, and optional Gemini."""

from __future__ import annotations

import builtins
import json
import re
from collections import Counter
from pathlib import Path

import networkx as nx

from repomind.config import Settings
from repomind.contracts import (
    AssistantRequest,
    AssistantResponse,
    AuditFindingItem,
    EvaluationRunRecord,
    EvidenceItem,
    EvidencePack,
    IndexStatus,
    RelationshipType,
    RepoHealthAudit,
    RepositoryOverview,
    ResolutionType,
    SymbolType,
    UnresolvedBreakdown,
)
from repomind.rag.context_builder import ContextBuilder, estimate_tokens
from repomind.rag.gemini import GeminiClient

_BUILTIN_NAMES = frozenset(dir(builtins))
_COMMON_STDLIB_OR_METHOD_NAMES = frozenset(
    {
        "append",
        "extend",
        "insert",
        "pop",
        "clear",
        "copy",
        "update",
        "get",
        "setdefault",
        "items",
        "keys",
        "values",
        "add",
        "remove",
        "discard",
        "strip",
        "lstrip",
        "rstrip",
        "split",
        "splitlines",
        "rsplit",
        "join",
        "replace",
        "lower",
        "upper",
        "startswith",
        "endswith",
        "format",
        "encode",
        "decode",
        "read",
        "write",
        "read_text",
        "write_text",
        "read_bytes",
        "write_bytes",
        "exists",
        "is_file",
        "is_dir",
        "mkdir",
        "resolve",
        "relative_to",
        "rglob",
        "glob",
        "iterdir",
        "close",
        "commit",
        "rollback",
        "execute",
        "executemany",
        "fetchone",
        "fetchall",
        "dumps",
        "loads",
        "dump",
        "load",
        "match",
        "search",
        "findall",
        "sub",
        "compile",
        "info",
        "debug",
        "warning",
        "error",
        "exception",
        "run",
        "Popen",
        "sleep",
        "isoformat",
        "now",
        "utcnow",
        "model_dump",
        "model_validate",
        "model_copy",
        "Path",
        "PurePosixPath",
        "Field",
        "HTTPException",
        "Depends",
        "Query",
        "APIRouter",
        "FastAPI",
        "datetime",
        "timezone",
        "uuid4",
    }
)

_ENTRYPOINT_NAMES = frozenset(
    {
        "main",
        "create_app",
        "app",
        "cli",
        "run",
        "serve",
        "handler",
        "do_GET",
        "do_POST",
        "do_PUT",
        "do_DELETE",
        "do_PATCH",
        "do_OPTIONS",
    }
)

_ENTRYPOINT_DECORATOR_KEYWORDS = (
    "route",
    "get(",
    "post(",
    "put(",
    "delete(",
    "patch(",
    "command",
    "fixture",
    "property",
    "validator",
    "callback",
    "exception_handler",
    "on_event",
    "task",
)

_MARKER_RE = re.compile(r"#\s*(TODO|FIXME|XXX|HACK)\b[:\s]*(.*)", re.IGNORECASE)


def _is_builtin_or_stdlib_expr(expr: str | None) -> bool:
    if not expr:
        return False
    if expr.startswith("dynamic:"):
        return False
    parts = expr.split(".")
    head = parts[0]
    tail = parts[-1]
    if head in _BUILTIN_NAMES or tail in _COMMON_STDLIB_OR_METHOD_NAMES:
        return True
    if head in {"json", "os", "sys", "re", "math", "time", "datetime", "logging", "pathlib", "sqlite3", "hashlib", "subprocess", "typing", "collections", "itertools", "functools", "dataclasses", "enum", "unittest", "pytest", "asyncio", "http", "urllib", "csv", "io", "shutil", "tempfile", "argparse"}:
        return True
    return False


class RepoHealthAuditEngine:
    """Runs deterministic code hygiene, dead-code, test-gap, unresolved-call, and metric audits."""

    def audit(
        self,
        *,
        repository_id: str,
        snapshot_id: str | None,
        repo_root: Path,
        nx_graph: nx.MultiDiGraph,
        overview: RepositoryOverview,
        decorators_by_symbol_id: dict[str, list[str]],
        latest_eval: EvaluationRunRecord | None,
    ) -> RepoHealthAudit:
        """Analyze the active graph snapshot, source files, and latest evaluation metrics."""
        unused_symbols: list[AuditFindingItem] = []
        untested_hotspots: list[AuditFindingItem] = []
        complexity_hotspots: list[AuditFindingItem] = []
        leftover_markers: list[AuditFindingItem] = []
        orphan_modules: list[str] = []

        # 1. Inspect symbols for unused code, test gaps, and complexity
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") != "symbol":
                continue

            qname = attrs.get("qualified_name", "")
            name = attrs.get("name", "")
            file_path = attrs.get("file_path") or ""
            start_line = int(attrs.get("start_line") or 1)
            end_line = int(attrs.get("end_line") or start_line)
            raw_type = attrs.get("symbol_type")
            sym_type = SymbolType(raw_type) if raw_type else None
            is_test = bool(attrs.get("is_test", False))

            if is_test or file_path.startswith("tests/") or "/tests/" in f"/{file_path}":
                continue

            in_calls = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.CALLS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            in_imports = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.IMPORTS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            in_inherits = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.INHERITS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            in_tests = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.TESTS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            out_calls = sum(
                1
                for _u, _v, _k, d in nx_graph.out_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.CALLS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )

            decs = [d.lower() for d in decorators_by_symbol_id.get(nid, [])]
            has_entrypoint_decorator = any(
                kw in dec for dec in decs for kw in _ENTRYPOINT_DECORATOR_KEYWORDS
            )
            is_dunder = name.startswith("__") and name.endswith("__")
            is_entrypoint = (
                is_dunder
                or name in _ENTRYPOINT_NAMES
                or has_entrypoint_decorator
                or file_path.endswith("__main__.py")
                or file_path.endswith("__init__.py")
                or (sym_type == SymbolType.CLASS and (name.endswith("Error") or name.endswith("Exception")))
            )

            if not is_entrypoint and in_calls == 0 and in_imports == 0 and in_inherits == 0 and in_tests == 0:
                unused_symbols.append(
                    AuditFindingItem(
                        category="unused_code",
                        severity="warning",
                        title=f"Unreferenced {sym_type.value.lower() if sym_type else 'symbol'}: {name}",
                        detail=(
                            f"`{qname}` has 0 incoming calls, imports, inheritance, or test references. "
                            "Verify whether it is dead/scaffolded code that can be removed or wired into an entrypoint."
                        ),
                        symbol_id=nid,
                        qualified_name=qname,
                        file_path=file_path,
                        line=start_line,
                    )
                )

            if sym_type != SymbolType.CLASS and (in_calls >= 2 or out_calls >= 4) and in_tests == 0:
                untested_hotspots.append(
                    AuditFindingItem(
                        category="test_gap",
                        severity="action",
                        title=f"Untested hotspot: {name} ({in_calls} callers, {out_calls} callees)",
                        detail=(
                            f"`{qname}` has {in_calls} direct callers and {out_calls} outgoing calls, "
                            "but 0 direct `TESTS` edges in the dependency graph."
                        ),
                        symbol_id=nid,
                        qualified_name=qname,
                        file_path=file_path,
                        line=start_line,
                    )
                )

            span = end_line - start_line + 1
            if sym_type != SymbolType.CLASS and (span >= 45 or out_calls >= 8):
                complexity_hotspots.append(
                    AuditFindingItem(
                        category="complexity",
                        severity="info",
                        title=f"High-complexity function: {name} ({span} lines, {out_calls} callees)",
                        detail=(
                            f"`{qname}` spans {span} lines (L{start_line}-{end_line}) and calls {out_calls} symbols. "
                            "Splitting cohesive helper steps improves testability and shrinks Graph RAG context size."
                        ),
                        symbol_id=nid,
                        qualified_name=qname,
                        file_path=file_path,
                        line=start_line,
                    )
                )

        # 2. Orphaned modules (0 incoming imports, excluding entrypoints/tests/scripts)
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") != "module":
                continue
            fpath = attrs.get("file_path") or ""
            if (
                attrs.get("is_test")
                or fpath.endswith("__main__.py")
                or fpath.endswith("__init__.py")
                or fpath.startswith("scripts/")
                or "/scripts/" in f"/{fpath}"
            ):
                continue
            in_mods = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.IMPORTS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            if in_mods == 0:
                orphan_modules.append(fpath or attrs.get("qualified_name", nid))

        # 3. Scan source files for TODO/FIXME/pass-only/NotImplementedError markers
        seen_files = {
            attrs.get("file_path")
            for _n, attrs in nx_graph.nodes(data=True)
            if attrs.get("node_kind") == "module" and attrs.get("file_path")
        }
        root_resolved = Path(repo_root).resolve()
        for rel_path in sorted(seen_files):
            if not rel_path:
                continue
            disk_file = (root_resolved / Path(rel_path)).resolve()
            if not disk_file.is_relative_to(root_resolved) or not disk_file.is_file():
                continue
            try:
                lines = disk_file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
            except OSError:
                continue
            for idx, line_text in enumerate(lines, start=1):
                m = _MARKER_RE.search(line_text)
                if m:
                    leftover_markers.append(
                        AuditFindingItem(
                            category="leftover_stub",
                            severity="warning",
                            title=f"{m.group(1).upper()} marker in {Path(rel_path).name}:{idx}",
                            detail=m.group(2).strip() or line_text.strip(),
                            file_path=rel_path,
                            line=idx,
                        )
                    )
                elif "raise NotImplementedError" in line_text:
                    leftover_markers.append(
                        AuditFindingItem(
                            category="leftover_stub",
                            severity="warning",
                            title=f"Unimplemented stub in {Path(rel_path).name}:{idx}",
                            detail=line_text.strip(),
                            file_path=rel_path,
                            line=idx,
                        )
                    )

        # 4. Unresolved calls breakdown (stdlib/builtins vs dynamic/attribute calls)
        builtin_count = 0
        dynamic_count = 0
        expr_counter: Counter[str] = Counter()
        for _u, _v, _k, data in nx_graph.edges(keys=True, data=True):
            if (
                data.get("relationship") == RelationshipType.CALLS.value
                and data.get("resolution") != ResolutionType.RESOLVED.value
            ):
                expr = data.get("expression") or ""
                if _is_builtin_or_stdlib_expr(expr):
                    builtin_count += 1
                else:
                    dynamic_count += 1
                    if expr:
                        expr_counter[expr] += 1

        unresolved_breakdown = UnresolvedBreakdown(
            total_unresolved_calls=builtin_count + dynamic_count,
            builtin_or_stdlib_calls=builtin_count,
            dynamic_or_attribute_calls=dynamic_count,
            top_unresolved_expressions=expr_counter.most_common(8),
        )

        # 5. Metric & parameter recommendations based on latest evaluation + overview
        metric_recommendations = self._build_metric_recommendations(
            overview=overview,
            unresolved_breakdown=unresolved_breakdown,
            latest_eval=latest_eval,
        )

        unused_symbols.sort(key=lambda f: (f.file_path or "", f.line or 0))
        untested_hotspots.sort(key=lambda f: f.title)
        complexity_hotspots.sort(key=lambda f: f.title)

        return RepoHealthAudit(
            repository_id=repository_id,
            snapshot_id=snapshot_id,
            unused_symbols=unused_symbols[:25],
            untested_hotspots=untested_hotspots[:20],
            complexity_hotspots=complexity_hotspots[:15],
            leftover_markers=leftover_markers[:20],
            orphan_modules=sorted(orphan_modules)[:15],
            unresolved_breakdown=unresolved_breakdown,
            metric_recommendations=metric_recommendations,
        )

    @staticmethod
    def _build_metric_recommendations(
        *,
        overview: RepositoryOverview,
        unresolved_breakdown: UnresolvedBreakdown,
        latest_eval: EvaluationRunRecord | None,
    ) -> list[AuditFindingItem]:
        recs: list[AuditFindingItem] = []

        if unresolved_breakdown.total_unresolved_calls > 0:
            top_exprs = ", ".join(f"`{e}` ({c}x)" for e, c in unresolved_breakdown.top_unresolved_expressions[:4])
            recs.append(
                AuditFindingItem(
                    category="unresolved",
                    severity="info",
                    title=(
                        f"Unresolved Calls ({unresolved_breakdown.total_unresolved_calls}): "
                        f"{unresolved_breakdown.builtin_or_stdlib_calls} builtin/stdlib vs "
                        f"{unresolved_breakdown.dynamic_or_attribute_calls} dynamic/attribute"
                    ),
                    detail=(
                        "Most unresolved calls are Python builtins/stdlib/container methods "
                        f"({unresolved_breakdown.builtin_or_stdlib_calls}). The remaining "
                        f"{unresolved_breakdown.dynamic_or_attribute_calls} come from dynamic dispatch, "
                        "untyped attribute chains (`obj.method()`), or third-party SDKs"
                        + (f" (top: {top_exprs}). " if top_exprs else ". ")
                        + "Adding explicit Python type annotations on parameters/attributes and avoiding `getattr()` "
                        "improves static call resolution."
                    ),
                )
            )

        if latest_eval is None:
            recs.append(
                AuditFindingItem(
                    category="metrics",
                    severity="action",
                    title="No benchmark run recorded yet",
                    detail="Run the evaluation benchmark to measure Edge Precision/Recall, Recall@5, MRR, Citation Accuracy, and query latency.",
                )
            )
            return recs

        m = latest_eval.metrics or {}
        gm = m.get("graph_metrics", {}) if isinstance(m.get("graph_metrics"), dict) else {}
        rm = m.get("retrieval_metrics", {}) if isinstance(m.get("retrieval_metrics"), dict) else {}
        om = m.get("operational_metrics", {}) if isinstance(m.get("operational_metrics"), dict) else {}

        edge_prec = float(gm.get("edge_precision", 1.0))
        edge_rec = float(gm.get("edge_recall", 1.0))
        if edge_prec < 1.0 or edge_rec < 1.0:
            recs.append(
                AuditFindingItem(
                    category="metrics",
                    severity="info",
                    title=f"Edge Precision / Recall: {edge_prec:.2f} / {edge_rec:.2f}",
                    detail=(
                        "Precision below 1.00 occurs when two evaluated roots share callers/callees in a subproject or "
                        "extra transitive calls exist in the same module. Keep function names distinct across modules and "
                        "use explicit imports rather than wildcard/dynamic dispatch."
                    ),
                )
            )

        impact_prec = float(gm.get("impact_precision", 1.0))
        if impact_prec < 1.0:
            recs.append(
                AuditFindingItem(
                    category="metrics",
                    severity="info",
                    title=f"Impact Precision: {impact_prec:.2f}",
                    detail=(
                        "Depth-2 impact traversal includes indirect callers beyond direct Level-1 references. "
                        "Use `max_depth=1` or `direction='incoming'` when scoping tight blast-radius checks."
                    ),
                )
            )

        prec_at_5 = float(rm.get("precision_at_5", 1.0))
        if prec_at_5 < 0.6:
            recs.append(
                AuditFindingItem(
                    category="metrics",
                    severity="info",
                    title=f"Retrieval Precision@5: {prec_at_5:.2f} (Recall@5: {float(rm.get('recall_at_5', 1.0)):.2f})",
                    detail=(
                        "Each deterministic question expects 1 root symbol out of top-5 ranked results (theoretical max "
                        "Precision@5 = 0.20 for single-root questions). Recall@5 and MRR measure whether the right symbol ranks #1."
                    ),
                )
            )

        avg_ms = float(om.get("avg_query_ms", 0.0))
        if avg_ms > 50.0:
            recs.append(
                AuditFindingItem(
                    category="metrics",
                    severity="action",
                    title=f"Avg Query Latency: {avg_ms:.1f} ms",
                    detail=(
                        "Each search currently reloads the NetworkX graph from SQLite on request. Caching the active "
                        "snapshot graph in memory per `snapshot_id` or scoping queries with `max_depth=1` reduces latency to <20 ms."
                    ),
                )
            )

        avg_tok = float(om.get("avg_context_tokens", 0.0))
        if avg_tok > 0:
            recs.append(
                AuditFindingItem(
                    category="metrics",
                    severity="info",
                    title=f"Avg Context Tokens: {avg_tok:.0f} (vs full repo)",
                    detail=(
                        f"Graph RAG packages ~{avg_tok:.0f} tokens per query across {overview.python_file_count} Python files. "
                        "Set `token_budget=1500` and `max_roots=1` for concise edits, or `4000–8000` for wide cross-module refactors."
                    ),
                )
            )

        return recs


class RepoAssistant:
    """Answers repository improvement, metric optimization, and dead-code questions using local facts + optional Gemini."""

    def __init__(
        self,
        settings: Settings,
        context_builder: ContextBuilder,
        gemini: GeminiClient | None = None,
    ) -> None:
        self.settings = settings
        self.context_builder = context_builder
        self.gemini = gemini or GeminiClient(settings)
        self.auditor = RepoHealthAuditEngine()

    @staticmethod
    def _classify_intent(question: str) -> str:
        q = question.lower()
        if any(k in q for k in ("unused", "dead", "leftover", "unneeded", "cleanup", "clean up", "ai agent", "wrote", "no needs", "bloat", "redundant")):
            return "cleanup"
        if any(k in q for k in ("metric", "parameter", "precision", "recall", "latency", "token", "mrr", "unresolved", "citation", "benchmark", "score")):
            return "metrics"
        if any(k in q for k in ("test", "coverage", "untested")):
            return "tests"
        if any(k in q for k in ("improve", "better", "refactor", "issue", "problem", "audit", "recommend", "health")):
            return "improve"
        if any(
            k in q
            for k in (
                "what does",
                "what exactly",
                "what is this",
                "explain",
                "overview",
                "about this",
                "purpose",
                "summarize",
                "summary",
                "how does this project",
                "describe",
                "what project",
            )
        ):
            return "explain"
        return "general"

    @staticmethod
    def _collect_repo_context(
        *,
        repo_root: Path,
        file_paths: list[str],
        overview: RepositoryOverview,
        nx_graph: nx.MultiDiGraph,
    ) -> dict[str, object]:
        """Collect README, manifests, file inventory summary, and key non-Python excerpts safely."""
        root = Path(repo_root).resolve()
        ext_counts: Counter[str] = Counter()
        for fp in file_paths:
            ext = Path(fp).suffix.lower() or "(no ext)"
            ext_counts[ext] += 1

        readme_text = ""
        for candidate in ("README.md", "readme.md", "README.rst", "README.txt"):
            p = (root / candidate).resolve()
            if p.is_relative_to(root) and p.is_file():
                try:
                    readme_text = p.read_text(encoding="utf-8-sig", errors="replace")[:2800].strip()
                    break
                except OSError:
                    pass

        prioritized_files = sorted(
            file_paths,
            key=lambda p: (1 if p.startswith((".idea/", ".vscode/", ".eclipse/")) else 0, p),
        )

        manifest_excerpts: list[str] = []
        manifest_names = ("pyproject.toml", "package.json", "requirements.txt", "pom.xml", "docker-compose.yml")
        for fp in prioritized_files:
            if Path(fp).name.lower() in manifest_names and len(manifest_excerpts) < 4:
                p = (root / Path(fp)).resolve()
                if p.is_relative_to(root) and p.is_file():
                    try:
                        txt = p.read_text(encoding="utf-8-sig", errors="replace")[:700].strip()
                        manifest_excerpts.append(f"### {fp}\n```\n{txt}\n```")
                    except OSError:
                        pass

        source_samples: list[str] = []
        if overview.python_file_count == 0:
            code_exts = {".java", ".ts", ".tsx", ".js", ".jsx", ".sql", ".go", ".rs", ".cs", ".rb", ".php", ".html"}
            for fp in prioritized_files:
                if Path(fp).suffix.lower() in code_exts and len(source_samples) < 4:
                    p = (root / Path(fp)).resolve()
                    if p.is_relative_to(root) and p.is_file():
                        try:
                            lines = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()[:35]
                            source_samples.append(f"### {fp}\n```\n" + "\n".join(lines) + "\n```")
                        except OSError:
                            pass

        top_python_symbols: list[str] = []
        if overview.python_file_count > 0:
            for _nid, attrs in nx_graph.nodes(data=True):
                if attrs.get("node_kind") == "symbol" and not attrs.get("is_test"):
                    sig = attrs.get("signature") or attrs.get("qualified_name")
                    top_python_symbols.append(f"{attrs.get('qualified_name')} ({attrs.get('file_path')}:{attrs.get('start_line')}) — {sig}")
                    if len(top_python_symbols) >= 18:
                        break

        return {
            "ext_counts": dict(ext_counts.most_common(12)),
            "file_list": prioritized_files[:60],
            "readme_text": readme_text,
            "manifest_excerpts": manifest_excerpts,
            "source_samples": source_samples,
            "top_python_symbols": top_python_symbols,
        }

    def ask(
        self,
        request: AssistantRequest,
        *,
        repo_name: str,
        repo_root: Path,
        snapshot_id: str | None,
        index_status: IndexStatus,
        nx_graph: nx.MultiDiGraph,
        overview: RepositoryOverview,
        decorators_by_symbol_id: dict[str, list[str]],
        latest_eval: EvaluationRunRecord | None,
        file_paths: list[str] | None = None,
    ) -> AssistantResponse:
        """Analyze the repository and answer the user's question with verifiable citations."""
        audit = self.auditor.audit(
            repository_id=request.repository_id,
            snapshot_id=snapshot_id,
            repo_root=repo_root,
            nx_graph=nx_graph,
            overview=overview,
            decorators_by_symbol_id=decorators_by_symbol_id,
            latest_eval=latest_eval,
        )

        repo_context = self._collect_repo_context(
            repo_root=repo_root,
            file_paths=file_paths or [],
            overview=overview,
            nx_graph=nx_graph,
        )

        evidence_pack: EvidencePack | None = None
        if snapshot_id is not None:
            evidence_pack = self.context_builder.build_context(
                request.question,
                snapshot_id=snapshot_id,
                graph=nx_graph,
                index_status=index_status,
                token_budget=request.token_budget,
                max_roots=2,
                max_depth=2,
            )

        intent = self._classify_intent(request.question)
        selected_findings = self._select_findings(intent, audit)
        citations = evidence_pack.source_evidence[:10] if evidence_pack else []

        if self.gemini.is_configured:
            prompt = self._build_gemini_prompt(
                repo_name=repo_name,
                intent=intent,
                request=request,
                overview=overview,
                audit=audit,
                repo_context=repo_context,
                evidence_pack=evidence_pack,
                latest_eval=latest_eval,
            )
            gemini_res = self.gemini.generate_from_prompt(prompt, snapshot_id=snapshot_id)
            if gemini_res.answer:
                return AssistantResponse(
                    repository_id=request.repository_id,
                    snapshot_id=snapshot_id,
                    mode="gemini",
                    answer=gemini_res.answer,
                    findings=selected_findings,
                    citations=citations,
                    suggested_followups=self._followups(intent),
                    audit=audit,
                    evidence_pack=evidence_pack,
                )

        answer = self._synthesize_local_answer(
            repo_name=repo_name,
            question=request.question,
            intent=intent,
            overview=overview,
            audit=audit,
            repo_context=repo_context,
            evidence_pack=evidence_pack,
            latest_eval=latest_eval,
        )
        return AssistantResponse(
            repository_id=request.repository_id,
            snapshot_id=snapshot_id,
            mode="local",
            answer=answer,
            findings=selected_findings,
            citations=citations,
            suggested_followups=self._followups(intent),
            audit=audit,
            evidence_pack=evidence_pack,
        )

    @staticmethod
    def _select_findings(intent: str, audit: RepoHealthAudit) -> list[AuditFindingItem]:
        if intent == "explain":
            return []
        if intent == "cleanup":
            return [*audit.unused_symbols[:10], *audit.leftover_markers[:6]]
        if intent == "metrics":
            return audit.metric_recommendations
        if intent == "tests":
            return audit.untested_hotspots[:10]
        if intent == "general":
            return []
        return [
            *audit.metric_recommendations[:3],
            *audit.unused_symbols[:4],
            *audit.untested_hotspots[:4],
            *audit.complexity_hotspots[:3],
            *audit.leftover_markers[:3],
        ]

    @staticmethod
    def _followups(intent: str) -> list[str]:
        base = [
            "What unused or leftover AI-generated functions can I safely delete?",
            "How can I reduce unresolved calls and improve query latency?",
            "Which high-impact functions are missing unit tests?",
            "How can I split complex functions to improve this project?",
        ]
        if intent == "explain":
            return [
                "How can I improve this project?",
                "What unused or leftover AI-generated functions can I safely delete?",
                "How can I reduce unresolved calls and improve query latency?",
            ]
        if intent == "cleanup":
            return [base[2], base[1], base[3]]
        if intent == "metrics":
            return [base[0], base[2], base[3]]
        return base[:3]

    @staticmethod
    def _build_gemini_prompt(
        *,
        repo_name: str,
        intent: str,
        request: AssistantRequest,
        overview: RepositoryOverview,
        audit: RepoHealthAudit,
        repo_context: dict[str, object],
        evidence_pack: EvidencePack | None,
        latest_eval: EvaluationRunRecord | None,
    ) -> str:
        history_text = "\n".join(f"{m.role}: {m.content}" for m in request.history[-4:])
        file_list = repo_context.get("file_list", [])
        ext_counts = repo_context.get("ext_counts", {})
        readme_text = repo_context.get("readme_text", "")
        manifests = "\n\n".join(repo_context.get("manifest_excerpts", []))  # type: ignore[arg-type]
        source_samples = "\n\n".join(repo_context.get("source_samples", []))  # type: ignore[arg-type]
        top_py = "\n".join(repo_context.get("top_python_symbols", []))  # type: ignore[arg-type]

        repo_brief = (
            f"Repository: {repo_name}\n"
            f"Files scanned: {overview.file_count} (Python modules: {overview.python_file_count})\n"
            f"File extensions: {ext_counts}\n"
            f"Files inventory (sample): {file_list}\n"
            f"Python modules: {overview.modules}\n"
        )
        if readme_text:
            repo_brief += f"\n## README.md\n{readme_text}\n"
        if manifests:
            repo_brief += f"\n## Manifests & Configuration\n{manifests}\n"
        if top_py:
            repo_brief += f"\n## Key Python Symbols\n{top_py}\n"
        if source_samples:
            repo_brief += f"\n## Source File Excerpts\n{source_samples}\n"

        evidence_text = (
            GeminiClient.format_prompt(evidence_pack)
            if (evidence_pack and evidence_pack.root_symbols)
            else "No Python symbol chunks matched directly."
        )

        if intent in ("explain", "general"):
            return (
                "You are RepoMind AI's Senior Software Architect. Answer the developer's question directly, "
                "clearly, and specifically using ONLY the verified repository files, README, manifests, and code below.\n\n"
                f"User question: {request.question}\n"
                f"Recent conversation:\n{history_text or '(none)'}\n\n"
                f"Repository Context:\n{repo_brief}\n"
                f"Graph RAG Code Context:\n{evidence_text}\n\n"
                "Instructions:\n"
                "- Explain clearly what this project does, its services/modules, tech stack, and how the key files work together.\n"
                "- Cite real file paths and symbol names from the context above.\n"
                "- Note if the repository uses non-Python languages (e.g., Java, JS, SQL) where AST call-graph extraction is Python-only in RepoMind MVP.\n"
                "- Do NOT pad the response with generic advice about adding unit tests or monitoring complexity unless the user asked for improvements."
            )

        eval_json = json.dumps(latest_eval.metrics, indent=2) if latest_eval else "No benchmark run recorded."
        audit_summary = (
            f"Unused symbols: {[f.qualified_name for f in audit.unused_symbols[:8]]}\n"
            f"Untested hotspots: {[f.title for f in audit.untested_hotspots[:6]]}\n"
            f"Complexity hotspots: {[f.title for f in audit.complexity_hotspots[:5]]}\n"
            f"Leftover markers: {[f.title for f in audit.leftover_markers[:6]]}\n"
            f"Unresolved breakdown: {audit.unresolved_breakdown.model_dump()}\n"
            f"Evaluation metrics: {eval_json}\n"
        )
        return (
            "You are RepoMind AI's Senior Engineering Advisor. Answer the developer's question accurately, "
            "concisely, and practically using ONLY the verified repository facts below.\n\n"
            f"User question: {request.question}\n"
            f"Recent conversation:\n{history_text or '(none)'}\n\n"
            f"Repository Context:\n{repo_brief}\n"
            f"Deterministic Audit Facts:\n{audit_summary}\n"
            f"Code Context & Citations:\n{evidence_text}\n\n"
            "Instructions:\n"
            "- Cite exact symbol names and file:line references from the facts above.\n"
            "- Explain concrete steps to improve metrics, prune unused/leftover code, or harden tests.\n"
            "- Never invent file paths, metrics, or symbols not present in the context."
        )

    @staticmethod
    def _synthesize_local_answer(
        *,
        repo_name: str,
        question: str,
        intent: str,
        overview: RepositoryOverview,
        audit: RepoHealthAudit,
        repo_context: dict[str, object],
        evidence_pack: EvidencePack | None,
        latest_eval: EvaluationRunRecord | None,
    ) -> str:
        total_symbols = sum(overview.symbol_counts.values())
        total_edges = sum(overview.edge_counts.values())
        ub = audit.unresolved_breakdown

        lines: list[str] = []

        if intent == "explain":
            ext_counts = repo_context.get("ext_counts", {})
            readme_text = str(repo_context.get("readme_text", ""))
            file_list = list(repo_context.get("file_list", []))  # type: ignore[arg-type]
            lines.append(f"### What `{repo_name}` Does")
            if readme_text:
                readme_lines = [
                    ln.strip()
                    for ln in readme_text.splitlines()
                    if ln.strip()
                    and not ln.strip().startswith(("```", "<", "[!", "---", "==="))
                ]
                summary_lines = readme_lines[:8]
                lines.append("\n**From `README.md`:**")
                for ln in summary_lines:
                    lines.append(f"- {ln.lstrip('# ').strip()}")
            lines.append(
                f"\n**Repository Composition:** {overview.file_count} files "
                f"({overview.python_file_count} Python modules, extensions: `{ext_counts}`)."
            )
            if overview.modules:
                lines.append(f"- **Python Modules ({len(overview.modules)}):** {', '.join(f'`{m}`' for m in overview.modules[:12])}")
            if file_list:
                lines.append(f"- **Key Files:** {', '.join(f'`{fp}`' for fp in file_list[:15])}")
            if overview.python_file_count == 0:
                lines.append(
                    "\n*Note: This repository primarily uses non-Python files (so RepoMind's Python AST call-graph has 0 Python symbols, while full file inventory and README/manifest analysis are active).*"
                )
            return "\n".join(lines)

        if intent == "cleanup":
            lines.append(
                f"### Unused & Leftover Code Audit for `{repo_name}`\n"
                f"Scanned **{overview.python_file_count}** Python files and **{total_symbols}** extracted symbols:"
            )
            if audit.unused_symbols:
                lines.append(f"\n**1. Unreferenced symbols ({len(audit.unused_symbols)} candidates with 0 callers/imports/tests):**")
                for item in audit.unused_symbols[:8]:
                    lines.append(f"- `{item.qualified_name}` ({item.file_path}:{item.line}) — {item.detail}")
            else:
                lines.append("\n**1. Unreferenced symbols:** None detected — every non-entrypoint function/class has callers, imports, or test links.")

            if audit.orphan_modules:
                lines.append(f"\n**2. Standalone / unimported modules ({len(audit.orphan_modules)}):**")
                for mod in audit.orphan_modules[:8]:
                    lines.append(f"- `{mod}` (verify if it is a standalone script/entrypoint or unused helper)")

            if audit.leftover_markers:
                lines.append(f"\n**3. TODO / stub markers ({len(audit.leftover_markers)}):**")
                for marker in audit.leftover_markers[:6]:
                    lines.append(f"- **{marker.title}**: `{marker.detail}`")
            else:
                lines.append("\n**3. TODO / stub markers:** Clean — no `TODO`, `FIXME`, or `NotImplementedError` stubs found.")

            return "\n".join(lines)

        if intent == "metrics":
            lines.append(f"### Evaluation Metrics & Parameter Optimization for `{repo_name}`")
            if latest_eval:
                m = latest_eval.metrics
                gm = m.get("graph_metrics", {}) if isinstance(m.get("graph_metrics"), dict) else {}
                rm = m.get("retrieval_metrics", {}) if isinstance(m.get("retrieval_metrics"), dict) else {}
                cm = m.get("citation_metrics", {}) if isinstance(m.get("citation_metrics"), dict) else {}
                om = m.get("operational_metrics", {}) if isinstance(m.get("operational_metrics"), dict) else {}
                lines.append(
                    f"- **Current snapshot:** `{latest_eval.snapshot_id}` · "
                    f"Edge P/R `{gm.get('edge_precision', 1.0):.2f} / {gm.get('edge_recall', 1.0):.2f}` · "
                    f"Recall@5 `{rm.get('recall_at_5', 1.0):.2f}` · MRR `{rm.get('mrr', 1.0):.2f}` · "
                    f"Citation `{cm.get('citation_accuracy', 1.0):.2f}` · "
                    f"Latency `{om.get('avg_query_ms', 0.0):.1f} ms` · Avg Tokens `{om.get('avg_context_tokens', 0.0):.0f}`"
                )
            lines.append(
                f"\n**Why Unresolved Calls = {ub.total_unresolved_calls}:**\n"
                f"- **{ub.builtin_or_stdlib_calls}** are harmless Python builtins/stdlib/container methods (`len`, `print`, `.append`, `json.*`, etc.).\n"
                f"- **{ub.dynamic_or_attribute_calls}** are untyped attribute calls, third-party SDK calls, or dynamic dispatch (`getattr`)."
            )
            if ub.top_unresolved_expressions:
                top = ", ".join(f"`{e}` ({c}x)" for e, c in ub.top_unresolved_expressions[:5])
                lines.append(f"- Top non-stdlib unresolved expressions: {top}.")
            lines.append("\n**How to improve these parameters:**")
            for rec in audit.metric_recommendations:
                lines.append(f"- **{rec.title}**: {rec.detail}")
            return "\n".join(lines)

        if intent == "tests":
            lines.append(f"### Test Coverage Gap Analysis for `{repo_name}`")
            if audit.untested_hotspots:
                lines.append(f"Found **{len(audit.untested_hotspots)}** high-traffic symbols with `0` direct `TESTS` edges:")
                for item in audit.untested_hotspots[:8]:
                    lines.append(f"- **{item.title}** ({item.file_path}:{item.line})")
            else:
                lines.append("All high-caller/high-callee production symbols have direct test references.")
            return "\n".join(lines)

        if intent == "improve":
            lines.append(
                f"### Project Improvement Plan for `{repo_name}`\n"
                f"Analyzed **{overview.file_count}** files (**{overview.python_file_count}** Python), "
                f"**{total_symbols}** symbols, and **{total_edges}** graph edges:"
            )
            if audit.untested_hotspots:
                lines.append(f"\n**1. Add tests to high-impact hotspots ({len(audit.untested_hotspots)}):**")
                for item in audit.untested_hotspots[:4]:
                    lines.append(f"- `{item.qualified_name}` ({item.file_path}:{item.line}) — {item.detail}")
            if audit.unused_symbols:
                lines.append(f"\n**2. Review/prune unreferenced code ({len(audit.unused_symbols)} candidates):**")
                for item in audit.unused_symbols[:4]:
                    lines.append(f"- `{item.qualified_name}` ({item.file_path}:{item.line})")
            if audit.complexity_hotspots:
                lines.append(f"\n**3. Refactor large/high-fanout functions ({len(audit.complexity_hotspots)}):**")
                for item in audit.complexity_hotspots[:4]:
                    lines.append(f"- `{item.qualified_name}` ({item.file_path}:{item.line}) — {item.detail}")
            lines.append(
                f"\n**4. Static resolvability & Graph RAG tuning:**\n"
                f"- {ub.builtin_or_stdlib_calls} of {ub.total_unresolved_calls} unresolved calls are stdlib/builtins; "
                f"adding parameter type hints on the remaining {ub.dynamic_or_attribute_calls} dynamic/attribute calls improves call graph accuracy."
            )
            return "\n".join(lines)

        # General repository Q&A grounded in EvidencePack + Audit
        lines.append(f"### Answer for `{repo_name}` (`{question}`)")
        if evidence_pack and evidence_pack.root_symbols:
            lines.append("\n**Most relevant code locations:**")
            for sym in evidence_pack.root_symbols:
                lines.append(f"- `{sym.qualified_name}` ({sym.file_path}:{sym.start_line}-{sym.end_line})")
            if evidence_pack.direct_dependencies:
                deps = ", ".join(
                    f"`{d.name}` ({d.direction})" for d in evidence_pack.direct_dependencies[:6]
                )
                lines.append(f"- Direct connections: {deps}")
            if evidence_pack.relevant_tests:
                tests = ", ".join(f"`{t.name}`" for t in evidence_pack.relevant_tests[:5])
                lines.append(f"- Related tests: {tests}")
        else:
            lines.append(
                f"Indexed **{overview.python_file_count}** Python files, **{total_symbols}** symbols, "
                f"and **{len(overview.modules)}** modules. Try mentioning a specific function name or ask how to "
                "improve metrics, test gaps, or unused code."
            )
        return "\n".join(lines)
