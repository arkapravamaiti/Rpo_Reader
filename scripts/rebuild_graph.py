"""CLI script to force a clean graph rebuild for an already-registered repository."""

from __future__ import annotations

import argparse
from pathlib import Path

from repomind.config import get_settings
from repomind.services import RepoMindService


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild the dependency graph for a registered repository.")
    parser.add_argument("repository_id", type=str, help="Registered repository ID")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override REPOMIND_DATA_DIR")
    args = parser.parse_args()

    settings = get_settings(data_dir=args.data_dir) if args.data_dir else get_settings()
    service = RepoMindService(settings)
    job = service.index_repository(args.repository_id, force=True)
    print(f"Rebuilt repository {args.repository_id} -> snapshot {job.snapshot_id} ({job.status.value})")


if __name__ == "__main__":
    main()
