"""Phase 6 automated tests: impact traversal, cycles, risk scoring, tests, API/DB leads, persistence, isolation, export."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from repomind.api.app import create_app
from repomind.config import get_settings
from repomind.impact.engine import _classify_risk, render_markdown_report


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_risk_classifier_levels_and_reasons() -> None:
    low_lvl, low_score, low_reasons, _ = _classify_risk(
        direct_count=1,
        indirect_count=0,
        module_count=1,
        api_impact_count=0,
        db_impact_count=0,
        auth_touched=False,
        in_cycle=False,
        direct_test_count=1,
    )
    assert low_lvl == "LOW"
    assert low_score < 20
    assert low_reasons

    crit_lvl, crit_score, crit_reasons, _ = _classify_risk(
        direct_count=10,
        indirect_count=20,
        module_count=6,
        api_impact_count=2,
        db_impact_count=2,
        auth_touched=True,
        in_cycle=True,
        direct_test_count=0,
    )
    assert crit_lvl == "CRITICAL"
    assert crit_score >= 70
    assert any("cycle" in r.lower() for r in crit_reasons)
    assert any("does not prove no tests exist" in r.lower() for r in crit_reasons)


def test_phase6_impact_api_traversal_isolation_and_export(tmp_path: Path) -> None:
    repo = tmp_path / "impact_repo"
    other = tmp_path / "other_repo"

    _write(
        repo / "db" / "sqlite_store.py",
        """\
def fetch_user_token(user_id: str) -> str:
    return f"tok-{user_id}"
""",
    )
    _write(
        repo / "auth" / "service.py",
        """\
from db.sqlite_store import fetch_user_token

def verify_auth(user_id: str) -> bool:
    return bool(fetch_user_token(user_id))
""",
    )
    _write(
        repo / "api" / "routes.py",
        """\
from auth.service import verify_auth

def handle_login_endpoint(user_id: str) -> bool:
    return verify_auth(user_id)
""",
    )
    _write(
        repo / "tests" / "test_auth.py",
        """\
from auth.service import verify_auth

def test_verify_auth():
    assert verify_auth("u1") is True
""",
    )
    _write(other / "mod.py", "def noop():\n    return None\n")

    app = create_app(get_settings(data_dir=tmp_path / "data"))
    client = TestClient(app)

    ra = client.post("/api/repositories", json={"path": str(repo)}).json()["id"]
    rb = client.post("/api/repositories", json={"path": str(other)}).json()["id"]
    assert client.post(f"/api/repositories/{ra}/index").status_code == 202
    assert client.post(f"/api/repositories/{rb}/index").status_code == 202

    syms = client.get(f"/api/repositories/{ra}/symbols").json()
    tok_sym = next(s for s in syms if s["name"] == "fetch_user_token")

    # Selection mode: incoming multi-level blast radius reaches verify_auth (L1) and handle_login_endpoint (L2)
    res = client.post(
        "/api/impact/analyze",
        json={
            "repository_id": ra,
            "input_mode": "selection",
            "symbol_ids": [tok_sym["id"]],
            "direction": "incoming",
            "max_depth": 3,
            "persist": True,
        },
    )
    assert res.status_code == 200
    report = res.json()
    aid = report["analysis_id"]
    direct_names = {n["name"] for n in report["direct_impact"]}
    indirect_names = {n["name"] for n in report["indirect_impact"]}
    assert "verify_auth" in direct_names
    assert "handle_login_endpoint" in indirect_names
    assert len(report["api_impact"]) >= 1
    assert len(report["database_impact"]) >= 1
    assert len(report["tests"]["indirect"]) >= 1
    assert report["risk"]["level"] in ("MODERATE", "HIGH", "CRITICAL")
    assert all(c["verified"] is True for c in report["citations"] if c["file_path"] in {
        "db/sqlite_store.py", "auth/service.py", "api/routes.py"
    })

    # Proposed-change mode must honestly mark proposed_change=True
    prop = client.post(
        "/api/impact/analyze",
        json={
            "repository_id": ra,
            "input_mode": "description",
            "description": "change auth token verification logic",
            "persist": False,
        },
    )
    assert prop.status_code == 200
    assert prop.json()["proposed_change"] is True

    # Snapshot mode with single snapshot runs cleanly
    snap_res = client.post(
        "/api/impact/analyze",
        json={"repository_id": ra, "input_mode": "snapshot", "persist": False},
    )
    assert snap_res.status_code == 200
    assert snap_res.json()["snapshot_diff_summary"] is not None

    # History, retrieval, markdown export, and repository isolation
    hist = client.get("/api/impact/history", params={"repository_id": ra})
    assert hist.status_code == 200
    assert any(item["id"] == aid for item in hist.json())

    assert client.get(f"/api/impact/{aid}", params={"repository_id": rb}).status_code == 404

    md_resp = client.get(f"/api/impact/{aid}/report", params={"repository_id": ra})
    assert md_resp.status_code == 200
    assert "RepoMind Change Impact Report" in md_resp.text
    assert "Risk Reasons" in md_resp.text
    assert "RepoMind Change Impact Report" in render_markdown_report(report)
