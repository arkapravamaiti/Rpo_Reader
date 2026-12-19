"""Extensible multi-language analyzer abstractions and default registry."""

from repomind.parser.analyzers.base import AnalyzerCapability, LanguageAnalyzer, LanguageAnalyzerRegistry
from repomind.parser.analyzers.python_analyzer import PythonLanguageAnalyzer
from repomind.parser.analyzers.structural_analyzers import (
    GoAnalyzer,
    JavaAnalyzer,
    JavaScriptAnalyzer,
    TypeScriptAnalyzer,
)


def build_default_registry() -> LanguageAnalyzerRegistry:
    """Create a LanguageAnalyzerRegistry preloaded with Python and structural analyzers."""
    registry = LanguageAnalyzerRegistry()
    registry.register(PythonLanguageAnalyzer())
    registry.register(TypeScriptAnalyzer())
    registry.register(JavaScriptAnalyzer())
    registry.register(JavaAnalyzer())
    registry.register(GoAnalyzer())
    return registry


__all__ = [
    "AnalyzerCapability",
    "GoAnalyzer",
    "JavaAnalyzer",
    "JavaScriptAnalyzer",
    "LanguageAnalyzer",
    "LanguageAnalyzerRegistry",
    "PythonLanguageAnalyzer",
    "TypeScriptAnalyzer",
    "build_default_registry",
]
