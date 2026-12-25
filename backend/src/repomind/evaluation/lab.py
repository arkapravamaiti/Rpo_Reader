"""Phase 7 Testing Lab metrics engine: P@K, R@K, MRR, HitRate@K, NDCG@K, latency percentiles, regression diff."""

from __future__ import annotations

import math
import time
import uuid
from pathlib import Path
from typing import Any

from repomind.contracts import SearchRequest, ValidatedCitation, utc_now
from repomind.rag.citation_validator import validate_citations
from repomind.services import RepoMindService
from repomind.storage.repository_store import RepositoryStore


def compute_ndcg_at_k(ranked: list[str], relevant: set[str], k: int = 5) -> float:
    """Binary-relevance NDCG@K over ranked symbol or file identifiers."""
    if not relevant:
        return 0.0
    dcg = 0.0
    for idx, item in enumerate(ranked[:k], start=1):
        if item in relevant:
            dcg += 1.0 / math.log2(idx + 1)
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    return round(dcg / idcg, 4) if idcg > 0 else 0.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(math.ceil(pct * len(s))) - 1))
    return round(s[idx], 2)


def run_lab_evaluation(
    service: RepoMindService,
    repository_id: str,
    dataset: dict[str, Any],
    *,
    k: int = 5,
    token_budget: int = 4000,
) -> dict[str, Any]:
    """Execute real retrieval & citation evaluation over every case in dataset."""
    repo, snap, _graph = service._load_active_graph(repository_id)
    db = service._repo_db(repository_id)
    indexed_paths = {f.path.replace("\\", "/") for f in RepositoryStore(db).get_file_inventory(repository_id)}

    cases_out: list[dict[str, Any]] = []
    precisions: list[float] = []
    recalls: list[float] = []
    mrrs: list[float] = []
    hits_at_k: list[float] = []
    ndcgs: list[float] = []
    cite_validities: list[float] = []
    latencies: list[float] = []
    failure_counts: dict[str, int] = {}

    for case in dataset.get("cases", []):
        t0 = time.perf_counter()
        search_res = service.search_code(
            SearchRequest(
                repository_id=repository_id,
                query=case["question"],
                limit=max(k, 10),
                token_budget=token_budget,
                include_explanation=False,
            )
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies.append(latency_ms)

        retrieved_files = list(dict.fromkeys(r.file_path.replace("\\", "/") for r in search_res.results))
        retrieved_symbols = [r.qualified_name for r in search_res.results]
        retrieved_short_names = [r.name for r in search_res.results]

        expected_files = {f.replace("\\", "/") for f in case.get("expected_files", []) if f}
        expected_symbols = set(case.get("expected_symbols", []))

        # Match either file or symbol expectations
        matched_files = expected_files & set(retrieved_files[:k])
        matched_syms = {
            es for es in expected_symbols
            if es in retrieved_symbols[:k] or es in retrieved_short_names[:k]
        }

        total_expected = len(expected_files) + len(expected_symbols)
        total_matched = len(matched_files) + len(matched_syms)

        if total_expected > 0:
            recall = total_matched / total_expected
            denom = max(1, min(k, len(retrieved_symbols)))
            precision = min(1.0, total_matched / denom)
            hit = 1.0 if total_matched > 0 else 0.0

            rr = 0.0
            for idx, sym_res in enumerate(search_res.results[: max(k, 10)], start=1):
                if (
                    sym_res.file_path.replace("\\", "/") in expected_files
                    or sym_res.qualified_name in expected_symbols
                    or sym_res.name in expected_symbols
                ):
                    rr = 1.0 / idx
                    break
            target_set = expected_symbols or expected_files
            if expected_symbols:
                ranked_for_ndcg = [
                    r.name if r.name in expected_symbols else r.qualified_name
                    for r in search_res.results[: max(k, 10)]
                ]
            else:
                ranked_for_ndcg = retrieved_files
            ndcg = compute_ndcg_at_k(ranked_for_ndcg, target_set, k=k)
        else:
            recall = 0.0
            precision = 0.0
            hit = 0.0
            rr = 0.0
            ndcg = 0.0

        precisions.append(precision)
        recalls.append(recall)
        mrrs.append(rr)
        hits_at_k.append(hit)
        ndcgs.append(ndcg)

        # Validate returned citations against active snapshot & disk lines
        raw_cites = [
            ValidatedCitation(
                file_path=r.file_path,
                start_line=r.start_line,
                end_line=r.end_line,
                symbol_id=r.symbol_id,
                symbol_name=r.qualified_name,
                evidence_type="SYMBOL",
                retrieval_source="hybrid_rag",
                snapshot_id=snap.id,
            )
            for r in search_res.results[:k]
        ]
        val_cites = validate_citations(
            raw_cites,
            repo_root=Path(repo.root_path),
            indexed_paths=indexed_paths,
            snapshot_id=snap.id,
        )
        c_valid = (sum(1 for c in val_cites if c.verified) / len(val_cites)) if val_cites else 0.0
        cite_validities.append(c_valid)

        passed = (hit == 1.0 and c_valid >= 1.0) if total_expected > 0 else len(val_cites) > 0
        failure_category: str | None = None
        if not passed:
            if not search_res.results:
                failure_category = "MISSING_SOURCE_EVIDENCE"
            elif c_valid < 1.0:
                failure_category = "INVALID_CITATION"
            elif hit == 0.0:
                failure_category = "RETRIEVAL_MISS"
            else:
                failure_category = "INCORRECT_RANKING"
            failure_counts[failure_category] = failure_counts.get(failure_category, 0) + 1

        cases_out.append(
            {
                "case_id": case["id"],
                "question": case["question"],
                "category": case.get("category", "SYMBOL_SEARCH"),
                "expected_files": sorted(expected_files),
                "expected_symbols": sorted(expected_symbols),
                "retrieved_files": retrieved_files[:k],
                "retrieved_symbols": retrieved_symbols[:k],
                "precision_at_k": round(precision, 4),
                "recall_at_k": round(recall, 4),
                "mrr": round(rr, 4),
                "hit": bool(hit),
                "ndcg_at_k": ndcg,
                "citation_validity": round(c_valid, 4),
                "latency_ms": latency_ms,
                "passed": passed,
                "failure_category": failure_category,
            }
        )

    n = len(cases_out)
    passed_cnt = sum(1 for c in cases_out if c["passed"])
    summary = {
        "total_cases": n,
        "passed_cases": passed_cnt,
        "failed_cases": n - passed_cnt,
        "k": k,
        "precision_at_k": round(sum(precisions) / n, 4) if n else 0.0,
        "recall_at_k": round(sum(recalls) / n, 4) if n else 0.0,
        "mrr": round(sum(mrrs) / n, 4) if n else 0.0,
        "hit_rate_at_k": round(sum(hits_at_k) / n, 4) if n else 0.0,
        "ndcg_at_k": round(sum(ndcgs) / n, 4) if n else 0.0,
        "citation_validity_rate": round(sum(cite_validities) / n, 4) if n else 0.0,
        "avg_latency_ms": round(sum(latencies) / n, 2) if n else 0.0,
        "p50_latency_ms": _percentile(latencies, 0.5),
        "p95_latency_ms": _percentile(latencies, 0.95),
        "percentile_warning": "Sample count < 20; percentile estimates may be noisy." if 0 < n < 20 else None,
        "failure_counts": failure_counts,
    }
    return {
        "id": f"lab-{uuid.uuid4().hex[:12]}",
        "repository_id": repository_id,
        "dataset_id": dataset["id"],
        "dataset_version": int(dataset["version"]),
        "snapshot_id": snap.id,
        "status": "COMPLETED",
        "summary": summary,
        "cases": cases_out,
        "config": {"k": k, "token_budget": token_budget, "mode": "hybrid_retrieval"},
        "created_at": utc_now().isoformat(),
    }


def compare_lab_runs(run_a: dict[str, Any], run_b: dict[str, Any]) -> dict[str, Any]:
    """Compare two persisted Testing Lab runs and highlight regressions/improvements."""
    sa = run_a.get("summary", {})
    sb = run_b.get("summary", {})
    metric_keys = [
        "precision_at_k",
        "recall_at_k",
        "mrr",
        "hit_rate_at_k",
        "ndcg_at_k",
        "citation_validity_rate",
        "avg_latency_ms",
    ]
    deltas = {
        mk: round(float(sb.get(mk, 0.0)) - float(sa.get(mk, 0.0)), 4)
        for mk in metric_keys
    }
    cases_a = {c["case_id"]: c for c in run_a.get("cases", [])}
    cases_b = {c["case_id"]: c for c in run_b.get("cases", [])}
    regressed: list[str] = []
    improved: list[str] = []
    for cid in sorted(set(cases_a.keys()) & set(cases_b.keys())):
        pa, pb = bool(cases_a[cid]["passed"]), bool(cases_b[cid]["passed"])
        if pa and not pb:
            regressed.append(cid)
        elif not pa and pb:
            improved.append(cid)

    compatible = run_a.get("dataset_id") == run_b.get("dataset_id")
    return {
        "run_a_id": run_a["id"],
        "run_b_id": run_b["id"],
        "compatible_datasets": compatible,
        "warning": None if compatible else "Runs use different datasets; metric deltas may not be directly comparable.",
        "deltas": deltas,
        "regressed_cases": regressed,
        "improved_cases": improved,
    }
