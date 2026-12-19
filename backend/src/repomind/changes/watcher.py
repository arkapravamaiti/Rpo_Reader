"""Debounced filesystem watcher for detecting repository modifications."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from repomind.config import Settings


class DebouncedChangeQueue:
    """Coalesces rapid filesystem events on the same paths before dispatching a sync callback."""

    def __init__(
        self,
        callback: Callable[[set[str]], None],
        *,
        debounce_seconds: float = 0.25,
    ) -> None:
        self._callback = callback
        self._debounce_seconds = debounce_seconds
        self._lock = threading.Lock()
        self._pending: set[str] = set()
        self._timer: threading.Timer | None = None

    def push(self, relative_path: str) -> None:
        """Queue a changed relative POSIX path and reset the debounce window."""
        normalized = relative_path.replace("\\", "/")
        with self._lock:
            self._pending.add(normalized)
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self._debounce_seconds, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def flush(self) -> set[str]:
        """Immediately dispatch and clear all queued paths."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if not self._pending:
                return set()
            batch = set(self._pending)
            self._pending.clear()
        self._callback(batch)
        return batch

    def close(self) -> None:
        """Cancel any pending timer without dispatching."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._pending.clear()


class RepositoryWatcher:
    """Watches a repository directory using watchdog/watchfiles or polling fallback."""

    def __init__(
        self,
        repo_root: Path,
        settings: Settings,
        on_changes: Callable[[set[str]], None],
        *,
        debounce_seconds: float = 0.25,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.settings = settings
        self._excluded_dirs = {d.lower() for d in settings.default_excluded_dirs}
        self._queue = DebouncedChangeQueue(on_changes, debounce_seconds=debounce_seconds)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._observer: object | None = None

    def _should_ignore(self, abs_path: Path) -> bool:
        try:
            rel = abs_path.resolve().relative_to(self.repo_root)
        except ValueError:
            return True
        for part in rel.parts[:-1]:
            if part.lower() in self._excluded_dirs:
                return True
        name = abs_path.name
        if name.endswith((".tmp", ".swp", ".swx", "~")) or name in {".DS_Store"}:
            return True
        return False

    def _handle_raw_path(self, raw_path: str) -> None:
        path = Path(raw_path)
        if self._should_ignore(path):
            return
        try:
            rel = path.resolve().relative_to(self.repo_root).as_posix()
        except ValueError:
            return
        self._queue.push(rel)

    def start(self) -> None:
        """Start observing filesystem changes in a background daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer

            watcher_self = self

            class _Handler(FileSystemEventHandler):
                def on_any_event(self, event) -> None:  # type: ignore[override]
                    if not event.is_directory and getattr(event, "src_path", None):
                        watcher_self._handle_raw_path(event.src_path)
                    if not event.is_directory and getattr(event, "dest_path", None):
                        watcher_self._handle_raw_path(event.dest_path)

            observer = Observer()
            observer.schedule(_Handler(), str(self.repo_root), recursive=True)
            observer.start()
            self._observer = observer
            return
        except ImportError:
            pass

        # Fallback: watchfiles if available, else lightweight stat polling
        self._thread = threading.Thread(target=self._run_fallback_watch, daemon=True)
        self._thread.start()

    def _run_fallback_watch(self) -> None:
        try:
            from watchfiles import watch

            for changes in watch(self.repo_root, stop_event=self._stop_event, debounce=200):
                for _change_type, raw_path in changes:
                    self._handle_raw_path(raw_path)
                if self._stop_event.is_set():
                    break
            return
        except ImportError:
            pass

        last_snapshot = self._stat_snapshot()
        while not self._stop_event.wait(0.3):
            current = self._stat_snapshot()
            for rel_path in set(current.keys()) | set(last_snapshot.keys()):
                if current.get(rel_path) != last_snapshot.get(rel_path):
                    self._queue.push(rel_path)
            last_snapshot = current

    def _stat_snapshot(self) -> dict[str, tuple[int, int]]:
        snapshot: dict[str, tuple[int, int]] = {}
        for path in self.repo_root.rglob("*"):
            if not path.is_file() or self._should_ignore(path):
                continue
            try:
                st = path.stat()
                rel = path.relative_to(self.repo_root).as_posix()
                snapshot[rel] = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
        return snapshot

    def stop(self) -> None:
        """Stop watching and discard pending debounced timers."""
        self._stop_event.set()
        if self._observer is not None:
            self._observer.stop()  # type: ignore[attr-defined]
            self._observer.join(timeout=2.0)  # type: ignore[attr-defined]
            self._observer = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._queue.close()

    def flush(self) -> set[str]:
        """Flush any queued filesystem events immediately (useful in deterministic tests)."""
        return self._queue.flush()
