"""CLI script to register and index a local Python repository."""

from __future__ import annotations

import argparse
from pathlib import Path

from repomind.config import get_settings
from repomind.services import RepoMindService


def main() -> None:
    parser = argparse.ArgumentParser(description="Register and index a local Python repository.")
    parser.add_argument("path", type=Path, help="Path to local Python repository")
    parser.add_argument("--name", type=str, default=None, help="Optional repository display name")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override REPOMIND_DATA_DIR")
    parser.add_argument("--force", action="store_true", help="Force full re-index")
    args = parser.parse_args()

    settings = get_settings(data_dir=args.data_dir) if args.data_dir else get_settings()
    service = RepoMindService(settings)
    repo = service.register_local_repository(args.path, name=args.name)
    job = service.index_repository(repo.id, force=args.force)
    overview = service.get_repository_overview(repo.id)

    print(f"Repository ID: {repo.id}")
    print(f"Snapshot ID:   {job.snapshot_id}")
    print(f"Status:        {job.status.value}")
    print(f"Files:         {overview.file_count} (Python: {overview.python_file_count})")
    print(f"Symbols:       {sum(overview.symbol_counts.values())}")
    print(f"Edges:         {sum(overview.edge_counts.values())}")


if __name__ == "__main__":
    main()
