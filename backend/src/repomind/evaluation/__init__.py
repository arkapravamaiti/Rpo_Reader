"""Evaluation framework: datasets, ground truth, metrics, and benchmark runner."""

from repomind.evaluation.benchmark import BenchmarkReport, BenchmarkRunner
from repomind.evaluation.citation_metrics import compute_citation_accuracy
from repomind.evaluation.dataset_generator import DeterministicDatasetGenerator
from repomind.evaluation.graph_metrics import compute_graph_metrics
from repomind.evaluation.ground_truth import (
    CitationExpectation,
    DatasetType,
    EvaluationCase,
    GroundTruthDataset,
)
from repomind.evaluation.retrieval_metrics import compute_retrieval_metrics

__all__ = [
    "BenchmarkReport",
    "BenchmarkRunner",
    "CitationExpectation",
    "DatasetType",
    "DeterministicDatasetGenerator",
    "EvaluationCase",
    "GroundTruthDataset",
    "compute_citation_accuracy",
    "compute_graph_metrics",
    "compute_retrieval_metrics",
]
