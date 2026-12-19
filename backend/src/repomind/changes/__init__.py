"""Change intelligence: filesystem watching, Git diff inspection, classification, and atomic sync."""

from repomind.changes.change_classifier import ChangeClassifier
from repomind.changes.git_diff import GitDiffInspector
from repomind.changes.incremental_indexer import IncrementalIndexer
from repomind.changes.synchronizer import GraphSynchronizer
from repomind.changes.watcher import DebouncedChangeQueue, RepositoryWatcher

__all__ = [
    "ChangeClassifier",
    "DebouncedChangeQueue",
    "GitDiffInspector",
    "GraphSynchronizer",
    "IncrementalIndexer",
    "RepositoryWatcher",
]
