"""Unit tests for LanguageAnalyzerRegistry, PythonLanguageAnalyzer, and structural analyzers."""

from __future__ import annotations

from pathlib import Path

from repomind.config import get_settings
from repomind.contracts import ParseStatus, SymbolType
from repomind.ingestion.scanner import RepositoryScanner
from repomind.parser.analyzers import build_default_registry


def test_default_registry_analyzes_python_ts_js_java_and_go(tmp_path: Path) -> None:
    repo = tmp_path / "polyglot"
    repo.mkdir()
    (repo / "app.py").write_text("def py_entry():\n    return 1\n", encoding="utf-8")
    (repo / "web.ts").write_text(
        "import { api } from './api';\nexport class Client {}\nexport async function fetchUser(id: string) {}\n",
        encoding="utf-8",
    )
    (repo / "ui.js").write_text("const render = (x) => x;\n", encoding="utf-8")
    (repo / "Service.java").write_text(
        "import java.util.List;\npublic class Service {\n    public String greet(String name) { return name; }\n}\n",
        encoding="utf-8",
    )
    (repo / "main.go").write_text(
        'import (\n    "fmt"\n)\ntype Server struct{}\nfunc HandleReq() {}\n',
        encoding="utf-8",
    )

    settings = get_settings(data_dir=tmp_path / "data")
    inventory = RepositoryScanner(settings).scan("polyglot", repo)
    langs = {f.path: (f.language, f.processable) for f in inventory.eligible_files}
    assert langs["app.py"] == ("python", True)
    assert langs["web.ts"] == ("typescript", False)
    assert langs["ui.js"] == ("javascript", False)
    assert langs["Service.java"] == ("java", False)
    assert langs["main.go"] == ("go", False)

    registry = build_default_registry()
    assert registry.supported_languages() == ["go", "java", "javascript", "python", "typescript"]

    parsed = registry.parse_repository_files(repo, inventory.eligible_files, repository_id="polyglot")
    by_path = {p.file_path: p for p in parsed}

    assert all(p.parse_status == ParseStatus.PARSED for p in parsed)
    assert [s.name for s in by_path["app.py"].symbols] == ["py_entry"]
    assert [(s.name, s.symbol_type) for s in by_path["web.ts"].symbols] == [
        ("Client", SymbolType.CLASS),
        ("fetchUser", SymbolType.ASYNC_FUNCTION),
    ]
    assert [s.name for s in by_path["ui.js"].symbols] == ["render"]
    assert [(s.name, s.symbol_type) for s in by_path["Service.java"].symbols] == [
        ("Service", SymbolType.CLASS),
        ("greet", SymbolType.METHOD),
    ]
    assert [(s.name, s.symbol_type) for s in by_path["main.go"].symbols] == [
        ("Server", SymbolType.CLASS),
        ("HandleReq", SymbolType.FUNCTION),
    ]
