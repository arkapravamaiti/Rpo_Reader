"""Unit and API tests for circular dependency detection and architecture anti-pattern analysis."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from repomind.api.app import create_app
from repomind.config import get_settings
from repomind.services import RepoMindService


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_detects_module_package_inheritance_cycles_without_lazy_import_false_positives(tmp_path: Path) -> None:
    repo = tmp_path / "cycles_repo"
    # Module import cycle across two packages: pkg_a.alpha <-> pkg_b.beta
    _write(repo / "pkg_a" / "__init__.py", "")
    _write(repo / "pkg_b" / "__init__.py", "")
    _write(repo / "pkg_a" / "alpha.py", "from pkg_b.beta import beta_fn\n\ndef alpha_fn():\n    return beta_fn()\n")
    _write(repo / "pkg_b" / "beta.py", "from pkg_a.alpha import alpha_fn\n\ndef beta_fn():\n    return alpha_fn()\n")

    # Lazy function-scoped import must NOT create a top-level import cycle
    _write(repo / "lazy_x.py", "import lazy_y\n\ndef run_x():\n    return lazy_y.fn_y()\n")
    _write(repo / "lazy_y.py", "def fn_y():\n    import lazy_x\n    return lazy_x\n")

    # Inheritance cycle
    _write(
        repo / "inh.py",
        "class Parent(Child):\n    pass\n\nclass Child(Parent):\n    pass\n",
    )

    settings = get_settings(data_dir=tmp_path / "data", gemini_api_key=None)
    app = create_app(settings)
    client = TestClient(app)
    service: RepoMindService = app.state.service

    reg = service.register_local_repository(repo)
    service.index_repository(reg.id)

    cycles_resp = client.get(f"/api/repositories/{reg.id}/cycles")
    assert cycles_resp.status_code == 200
    cycles = cycles_resp.json()
    kinds = {c["cycle_kind"] for c in cycles}

    assert "module_import" in kinds
    assert "package_import" in kinds
    assert "inheritance" in kinds

    # Lazy-import pair must NOT appear in module_import cycles
    mod_cycles = [c for c in cycles if c["cycle_kind"] == "module_import"]
    assert all({"lazy_x", "lazy_y"} != set(c["nodes"]) for c in mod_cycles)

    audit_resp = client.get(f"/api/repositories/{reg.id}/audit")
    assert audit_resp.status_code == 200
    audit = audit_resp.json()
    assert len(audit["circular_dependencies"]) >= 3
    assert any(f["category"] == "circular_dependency" for f in audit["architecture_findings"])
