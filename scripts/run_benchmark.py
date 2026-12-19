"""CLI script to run RepoMind evaluation benchmarks and export Markdown/JSON reports."""

from __future__ import annotations

import argparse
from pathlib import Path

from repomind.config import get_settings
from repomind.evaluation.benchmark import BenchmarkRunner
from repomind.evaluation.ground_truth import GroundTruthDataset
from repomind.services import RepoMindService


def main() -> None:
    parser = argparse.ArgumentParser(description="Run RepoMind evaluation benchmark.")
    parser.add_argument("repository_id", type=str, help="Registered repository ID")
    parser.add_argument("--dataset", type=Path, default=None, help="Optional ground-truth JSON dataset path")
    parser.add_argument("--out-dir", type=Path, default=Path("eval/reports"), help="Directory to write reports")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override REPOMIND_DATA_DIR")
    args = parser.parse_args()

    settings = get_settings(data_dir=args.data_dir) if args.data_dir else get_settings()
    service = RepoMindService(settings)
    dataset = GroundTruthDataset.load_json(args.dataset) if args.dataset else None

    report = BenchmarkRunner(service).run(args.repository_id, dataset=dataset, persist=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / f"{report.run_id}.json"
    md_path = args.out_dir / f"{report.run_id}.md"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(report.to_markdown(), encoding="utf-8")

    print(report.to_markdown())
    print(f"\nSaved JSON report: {json_path}")
    print(f"Saved Markdown report: {md_path}")


if __name__ == "__main__":
    main()
