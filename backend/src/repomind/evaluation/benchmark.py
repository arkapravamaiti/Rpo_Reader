"""End-to-end benchmark runner executing datasets and persisting evaluation reports."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from repomind.contracts import (
    EvaluationRunRecord,
    EvidenceItem,
    SearchRequest,
    utc_now,
)
from repomind.evaluation.citation_metrics import (
    CitationEvaluationMetrics,
    compute_citation_accuracy,
)
from repomind.evaluation.dataset_generator import DeterministicDatasetGenerator
from repomind.evaluation.graph_metrics import (
    GraphEvaluationMetrics,
    compute_graph_metrics,
)
from repomind.evaluation.ground_truth import (
    CitationExpectation,
    GroundTruthDataset,
    save_cases_to_db,
)
from repomind.evaluation.retrieval_metrics import (
    RetrievalEvaluationMetrics,
    compute_retrieval_metrics,
)
from repomind.services import RepoMindService
from repomind.storage.database import DatabaseManager
from repomind.storage.graph_store import GraphStore


class OperationalMetrics(BaseModel):
    """Latency, caching, and token budget operational metrics."""

    cases_evaluated: int = 0
    avg_query_ms: float = 0.0
    p50_query_ms: float = 0.0
    p95_query_ms: float = 0.0
    cache_hit_ratio: float = 0.0
    avg_context_tokens: float = 0.0
    total_benchmark_ms: float = 0.0


class BenchmarkReport(BaseModel):
    """Complete structured evaluation benchmark report."""

    run_id: str
    repository_id: str
    snapshot_id: str | None = None
    dataset_name: str
    graph_metrics: GraphEvaluationMetrics
    retrieval_metrics: RetrievalEvaluationMetrics
    citation_metrics: CitationEvaluationMetrics
    operational_metrics: OperationalMetrics
    created_at: datetime = Field(default_factory=utc_now)

    def to_markdown(self) -> str:
        """Render the benchmark report as a clean Markdown summary."""
        return "\n".join(
            [
                f"# RepoMind Evaluation Report ({self.run_id})",
                f"- **Repository:** `{self.repository_id}`",
                f"- **Snapshot:** `{self.snapshot_id or 'none'}`",
                f"- **Dataset:** `{self.dataset_name}` ({self.operational_metrics.cases_evaluated} cases)",
                "",
                "## Graph Accuracy",
                f"- Edge Precision: **{self.graph_metrics.edge_precision:.4f}**",
                f"- Edge Recall: **{self.graph_metrics.edge_recall:.4f}**",
                f"- Impact Precision: **{self.graph_metrics.impact_precision:.4f}**",
                f"- Impact Recall: **{self.graph_metrics.impact_recall:.4f}**",
                f"- Execution Path Accuracy: **{self.graph_metrics.execution_path_accuracy:.4f}**",
                "",
                "## Graph RAG Retrieval",
                f"- Recall@5: **{self.retrieval_metrics.recall_at_5:.4f}**",
                f"- Precision@5: **{self.retrieval_metrics.precision_at_5:.4f}**",
                f"- MRR: **{self.retrieval_metrics.mrr:.4f}**",
                f"- Context Coverage: **{self.retrieval_metrics.context_coverage:.4f}**",
                "",
                "## Citation Accuracy",
                f"- Citation Accuracy: **{self.citation_metrics.citation_accuracy:.4f}**",
                f"- Valid Reference Rate: **{self.citation_metrics.valid_reference_rate:.4f}**",
                "",
                "## Operational Efficiency",
                f"- Avg / P50 / P95 Query Time: **{self.operational_metrics.avg_query_ms:.2f} / {self.operational_metrics.p50_query_ms:.2f} / {self.operational_metrics.p95_query_ms:.2f} ms**",
                f"- Graph Cache Hit Ratio: **{self.operational_metrics.cache_hit_ratio:.2%}**",
                f"- Avg Context Tokens: **{self.operational_metrics.avg_context_tokens:.1f}**",
            ]
        )


class BenchmarkRunner:
    """Runs ground-truth evaluation benchmarks and persists results to SQLite and disk."""

    def __init__(self, service: RepoMindService) -> None:
        self.service = service
        self.generator = DeterministicDatasetGenerator()

    def run(
        self,
        repository_id: str,
        *,
        dataset: GroundTruthDataset | None = None,
        persist: bool = True,
    ) -> BenchmarkReport:
        """Execute all cases in dataset (or auto-generate deterministic cases) and compute metrics."""
        t0 = time.perf_counter()
        repo = self.service.get_repository(repository_id)
        db = DatabaseManager(self.service.settings.get_repository_db_path(repository_id))
        snapshot, resolved_graph = GraphStore(db).load_resolved_graph(repository_id)

        active_dataset = dataset or self.generator.generate_from_graph(resolved_graph)
        if persist and active_dataset.cases:
            save_cases_to_db(db, repository_id, active_dataset.cases)

        retrieval_inputs: list[tuple[list[str], set[str], set[str], set[str]]] = []
        edge_expectations: list[list[tuple[str, str, str]]] = []
        impact_pairs: list[tuple[set[str], set[str]]] = []
        path_pairs: list[tuple[list[list[str]], list[str]]] = []
        citation_inputs: list[tuple[list[EvidenceItem], list[CitationExpectation]]] = []

        query_timings_ms: list[float] = []
        token_counts: list[int] = []

        for case in active_dataset.cases:
            q_start = time.perf_counter()
            search_resp = self.service.search_code(
                SearchRequest(
                    repository_id=repository_id,
                    query=case.question,
                    limit=10,
                    max_depth=2,
                    include_explanation=False,
                )
            )
            q_ms = (time.perf_counter() - q_start) * 1000.0
            query_timings_ms.append(q_ms)
            token_counts.append(search_resp.evidence_pack.estimated_tokens)

            ranked_qnames = [r.qualified_name for r in search_resp.results]
            context_qnames = (
                {r.qualified_name for r in search_resp.evidence_pack.root_symbols}
                | {d.qualified_name for d in search_resp.evidence_pack.direct_dependencies}
                | {d.qualified_name for d in search_resp.evidence_pack.indirect_dependencies}
            )
            retrieval_inputs.append(
                (
                    ranked_qnames,
                    set(case.expected_symbols),
                    set(case.expected_dependencies),
                    context_qnames,
                )
            )

            if case.expected_edges:
                edge_expectations.append(case.expected_edges)

            if case.expected_impact_nodes and case.root_symbol:
                impact_res = self.service.get_impact_analysis(
                    repository_id,
                    case.root_symbol,
                    max_depth=2,
                    direction="incoming",
                )
                predicted_impact = {
                    n.qualified_name
                    for nodes in impact_res.levels.values()
                    for n in nodes
                    if n.node_kind == "symbol"
                }
                impact_pairs.append((predicted_impact, set(case.expected_impact_nodes)))

            if case.expected_execution_path and len(case.expected_execution_path) >= 2:
                exec_res = self.service.get_execution_path(
                    repository_id,
                    case.expected_execution_path[0],
                    case.expected_execution_path[-1],
                )
                predicted_paths = [
                    [node.qualified_name for node in path]
                    for path in exec_res.paths
                ]
                path_pairs.append((predicted_paths, case.expected_execution_path))

            if case.expected_citations or search_resp.evidence_pack.source_evidence:
                citation_inputs.append(
                    (search_resp.evidence_pack.source_evidence, case.expected_citations)
                )

        graph_metrics = compute_graph_metrics(
            resolved_graph=resolved_graph,
            case_edge_expectations=edge_expectations,
            case_impact_pairs=impact_pairs,
            case_path_pairs=path_pairs,
        )
        retrieval_metrics = compute_retrieval_metrics(retrieval_inputs, k=5)
        citation_metrics = compute_citation_accuracy(
            repo_root=Path(repo.root_path),
            case_citations=citation_inputs,
        )

        total_ms = (time.perf_counter() - t0) * 1000.0
        sorted_timings = sorted(query_timings_ms)
        if sorted_timings:
            mid = len(sorted_timings) // 2
            p50 = sorted_timings[mid] if len(sorted_timings) % 2 == 1 else (sorted_timings[mid - 1] + sorted_timings[mid]) / 2.0
            p95_idx = min(len(sorted_timings) - 1, int(0.95 * (len(sorted_timings) - 1)))
            p95 = sorted_timings[p95_idx]
            avg_ms = sum(sorted_timings) / len(sorted_timings)
        else:
            p50 = 0.0
            p95 = 0.0
            avg_ms = 0.0
        cache_stats = self.service.get_cache_stats()

        operational_metrics = OperationalMetrics(
            cases_evaluated=len(active_dataset.cases),
            avg_query_ms=round(avg_ms, 2),
            p50_query_ms=round(p50, 2),
            p95_query_ms=round(p95, 2),
            cache_hit_ratio=cache_stats.get("cache_hit_ratio", 0.0),
            avg_context_tokens=round(sum(token_counts) / len(token_counts), 1) if token_counts else 0.0,
            total_benchmark_ms=round(total_ms, 2),
        )

        run_id = f"eval-{uuid.uuid4().hex[:10]}"
        now = utc_now()
        report = BenchmarkReport(
            run_id=run_id,
            repository_id=repository_id,
            snapshot_id=snapshot.id,
            dataset_name=active_dataset.name,
            graph_metrics=graph_metrics,
            retrieval_metrics=retrieval_metrics,
            citation_metrics=citation_metrics,
            operational_metrics=operational_metrics,
            created_at=now,
        )

        if persist:
            metrics_payload = report.model_dump(mode="json")
            with db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO evaluation_runs (id, repository_id, snapshot_id, metrics_payload, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (run_id, repository_id, snapshot.id, json.dumps(metrics_payload), now.isoformat()),
                )

        return report
