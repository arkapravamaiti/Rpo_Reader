"""Graph RAG retrieval metrics: Recall@K, Precision@K, MRR, and context coverage."""

from __future__ import annotations

from pydantic import BaseModel


class RetrievalEvaluationMetrics(BaseModel):
    """Aggregated retrieval metrics across benchmark queries."""

    recall_at_5: float = 1.0
    precision_at_5: float = 1.0
    mrr: float = 1.0
    context_coverage: float = 1.0
    evaluated_cases: int = 0


def compute_retrieval_metrics(
    case_results: list[tuple[list[str], set[str], set[str], set[str]]],
    *,
    k: int = 5,
) -> RetrievalEvaluationMetrics:
    """Compute Recall@K, Precision@K, MRR, and Context Coverage.

    Each entry in case_results is:
      (ranked_qnames, expected_symbols, expected_dependencies, context_qnames)
    """
    if not case_results:
        return RetrievalEvaluationMetrics(evaluated_cases=0)

    recalls: list[float] = []
    precisions: list[float] = []
    rrs: list[float] = []
    coverages: list[float] = []

    for ranked_qnames, expected_symbols, expected_deps, context_qnames in case_results:
        top_k = ranked_qnames[:k]
        top_k_set = set(top_k)

        if expected_symbols:
            hits = len(top_k_set & expected_symbols)
            recalls.append(hits / len(expected_symbols))
            precisions.append(hits / min(k, max(1, len(top_k))))

            rr = 0.0
            for idx, qname in enumerate(ranked_qnames, start=1):
                if qname in expected_symbols:
                    rr = 1.0 / idx
                    break
            rrs.append(rr)

        if expected_deps:
            covered = len(context_qnames & expected_deps)
            coverages.append(covered / len(expected_deps))

    return RetrievalEvaluationMetrics(
        recall_at_5=round(sum(recalls) / len(recalls), 4) if recalls else 1.0,
        precision_at_5=round(sum(precisions) / len(precisions), 4) if precisions else 1.0,
        mrr=round(sum(rrs) / len(rrs), 4) if rrs else 1.0,
        context_coverage=round(sum(coverages) / len(coverages), 4) if coverages else 1.0,
        evaluated_cases=len(case_results),
    )
