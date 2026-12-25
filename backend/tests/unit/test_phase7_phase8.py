"""Automated tests for Phase 7 (Testing Lab, NDCG, datasets, import/export, regression diff, reviews) and Phase 8 (SEC-07, security headers, /ready, /api/system/status, backup)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from repomind.api.app import create_app
from repomind.config import get_settings
from repomind.evaluation.lab import compute_ndcg_at_k


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_ndcg_at_k_math() -> None:
    assert compute_ndcg_at_k(["a", "b", "c"], {"a"}, k=5) == 1.0
    assert 0.6 < compute_ndcg_at_k(["x", "a"], {"a"}, k=5) < 0.65
    assert compute_ndcg_at_k(["x", "y"], {"a"}, k=5) == 0.0


def test_phase7_lab_and_phase8_hardening(tmp_path: Path) -> None:
    repo = tmp_path / "lab_repo"
    other = tmp_path / "other_repo"
    _write(
        repo / "billing" / "calc.py",
        "def apply_tax(x: float) -> float:\n    return x * 1.18\n\ndef calc_total(p: float) -> float:\n    return apply_tax(p)\n",
    )
    _write(repo / ".env", "GEMINI_API_KEY=do_not_expose_this_secret\n")
    _write(other / "x.py", "def other():\n    return 1\n")

    app = create_app(get_settings(data_dir=tmp_path / "data"))
    client = TestClient(app)

    # Phase 8: /ready, /api/system/status, security headers
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.headers.get("x-content-type-options") == "nosniff"
    assert ready.headers.get("x-frame-options") == "DENY"

    sys_stat = client.get("/api/system/status")
    assert sys_stat.status_code == 200
    assert "api_key" not in str(sys_stat.json()).lower()

    ra = client.post("/api/repositories", json={"path": str(repo)}).json()["id"]
    rb = client.post("/api/repositories", json={"path": str(other)}).json()["id"]
    assert client.post(f"/api/repositories/{ra}/index").status_code == 202
    assert client.post(f"/api/repositories/{rb}/index").status_code == 202

    # Phase 8: SEC-07 secret file blocked in /source
    sec = client.get(f"/api/repositories/{ra}/source", params={"file_path": ".env"})
    assert sec.status_code == 403
    assert "do_not_expose_this_secret" not in sec.text

    # Phase 8: Atomic SQLite backup + integrity check
    bkp = client.post("/api/system/backup", params={"repository_id": ra})
    assert bkp.status_code == 200
    assert bkp.json()["integrity_check"] == "ok"

    # Phase 7: Dataset CRUD, duplicate rejection, CSV import, export
    ds = client.post("/api/evaluation/datasets", json={"repository_id": ra, "name": "Smoke Suite"}).json()
    ds_id = ds["id"]
    c1 = client.post(
        f"/api/evaluation/datasets/{ds_id}/cases",
        json={
            "repository_id": ra,
            "question": "Where is apply_tax implemented?",
            "expected_files": ["billing/calc.py"],
            "expected_symbols": ["apply_tax"],
        },
    )
    assert c1.status_code == 201
    case_id = c1.json()["id"]

    # Duplicate question rejected with 409
    dup = client.post(
        f"/api/evaluation/datasets/{ds_id}/cases",
        json={"repository_id": ra, "question": "Where is apply_tax implemented?"},
    )
    assert dup.status_code == 409

    # Repository isolation on dataset access
    assert client.get(f"/api/evaluation/datasets/{ds_id}", params={"repository_id": rb}).status_code == 404

    # CSV import
    csv_body = "question,expected_files,expected_symbols,category\nHow does calc_total work?,billing/calc.py,calc_total,FLOW\n"
    imp = client.post(
        "/api/evaluation/datasets/import",
        json={"repository_id": ra, "name": "Imported CSV", "format": "csv", "content": csv_body},
    )
    assert imp.status_code == 201
    assert imp.json()["added"] == 1

    # Export JSON
    exp = client.get(f"/api/evaluation/datasets/{ds_id}/export", params={"repository_id": ra, "format": "json"})
    assert exp.status_code == 200
    assert "apply_tax" in exp.text

    # Run lab evaluation twice & compare runs
    r1 = client.post("/api/evaluation/lab/run", json={"repository_id": ra, "dataset_id": ds_id, "k": 5}).json()
    r2 = client.post("/api/evaluation/lab/run", json={"repository_id": ra, "dataset_id": ds_id, "k": 5}).json()
    assert r1["summary"]["hit_rate_at_k"] == 1.0
    assert r1["summary"]["citation_validity_rate"] == 1.0
    assert r1["summary"]["ndcg_at_k"] > 0.0

    cmp_res = client.get(
        "/api/evaluation/lab/runs/compare",
        params={"repository_id": ra, "run_a": r1["id"], "run_b": r2["id"]},
    )
    assert cmp_res.status_code == 200
    assert cmp_res.json()["compatible_datasets"] is True

    # Human review persistence
    rev = client.post(
        "/api/evaluation/reviews",
        json={"repository_id": ra, "run_id": r1["id"], "case_id": case_id, "verdict": "correct"},
    )
    assert rev.status_code == 201
    revs = client.get("/api/evaluation/reviews", params={"repository_id": ra, "run_id": r1["id"]})
    assert revs.status_code == 200
    assert len(revs.json()) == 1
