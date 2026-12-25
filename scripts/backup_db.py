"""CLI utility to create verified online SQLite backups for all registered RepoMind repositories."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup_all(data_dir: Path) -> int:
    repos_dir = data_dir / "repositories"
    backup_dir = data_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    count = 0

    if not repos_dir.is_dir():
        print(f"No repositories directory found at {repos_dir}")
        return 0

    for db_file in sorted(repos_dir.rglob("*.sqlite3")):
        target = backup_dir / f"{db_file.stem}-{ts}.sqlite3"
        src = sqlite3.connect(db_file, timeout=30.0)
        dst = sqlite3.connect(target, timeout=30.0)
        try:
            src.backup(dst)
            check = dst.execute("PRAGMA integrity_check;").fetchone()
            status = check[0] if check else "unknown"
        finally:
            dst.close()
            src.close()
        print(f"Backed up {db_file.name} -> {target.name} (integrity={status}, bytes={target.stat().st_size})")
        count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Create verified SQLite backups for RepoMind.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    total = backup_all(args.data_dir)
    print(f"Done. Backed up {total} database(s).")


if __name__ == "__main__":
    main()
