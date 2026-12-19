"""Unit and API integration tests for RepoHealthAuditEngine and RepoAssistant."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from repomind.api.app import create_app
from repomind.config import get_settings
from repomind.contracts import AssistantRequest
from repomind.services import RepoMindService


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_repo_assistant_audit_detects_unused_code_test_gaps_and_metrics(tmp_path: Path) -> None:
    repo_dir = tmp_path / "assistant_repo"
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def calculate_total(price: float) -> float:
    return round(price * 1.18, 2)


def leftover_ai_helper(x: int) -> int:
    # TODO: remove this unused scaffold helper
    return x + 1
""",
    )
    _write(
        repo_dir / "billing" / "service.py",
        """\
from billing.calculator import calculate_total


def create_invoice(price: float) -> float:
    return calculate_total(price)


def preview_invoice(price: float) -> float:
    return calculate_total(price)
""",
    )
    _write(
        repo_dir / "tests" / "test_billing.py",
        """\
from billing.service import create_invoice


def test_create_invoice():
    assert create_invoice(100.0) == 118.0
""",
    )

    settings = get_settings(data_dir=tmp_path / "data", gemini_api_key=None)
    app = create_app(settings)
    client = TestClient(app)
    service: RepoMindService = app.state.service

    repo = service.register_local_repository(repo_dir)
    service.index_repository(repo.id)

    # Run evaluation first so metric recommendations inspect real benchmark data
    eval_resp = client.post("/api/evaluation/run", json={"repository_id": repo.id})
    assert eval_resp.status_code == 200

    # 1. Audit endpoint detects unused symbol, TODO marker, untested hotspot, and builtin unresolved breakdown
    audit_resp = client.get(f"/api/repositories/{repo.id}/audit")
    assert audit_resp.status_code == 200
    audit = audit_resp.json()
    unused_qnames = {f["qualified_name"] for f in audit["unused_symbols"]}
    assert "billing.calculator.leftover_ai_helper" in unused_qnames
    assert any("TODO" in m["title"] for m in audit["leftover_markers"])
    assert audit["unresolved_breakdown"]["builtin_or_stdlib_calls"] >= 1

    # 2. Cleanup question surfaces unused code & TODO marker
    cleanup_resp = client.post(
        "/api/assistant/ask",
        json={
            "repository_id": repo.id,
            "question": "What AI-generated unused code or leftover functions can be cleaned up?",
        },
    )
    assert cleanup_resp.status_code == 200
    cleanup_data = cleanup_resp.json()
    assert cleanup_data["mode"] == "local"
    assert "leftover_ai_helper" in cleanup_data["answer"]

    # 3. Metrics question explains unresolved calls & evaluation parameters
    metrics_resp = client.post(
        "/api/assistant/ask",
        json={
            "repository_id": repo.id,
            "question": "How can I improve unresolved calls, precision, recall, and latency metrics?",
        },
    )
    assert metrics_resp.status_code == 200
    metrics_data = metrics_resp.json()
    assert "Unresolved Calls" in metrics_data["answer"]
    assert len(metrics_data["findings"]) >= 1

    # 4. General improvement question returns concrete findings and follow-ups
    improve_resp = service.ask_assistant(
        AssistantRequest(
            repository_id=repo.id,
            question="How can I improve this project?",
        )
    )
    assert "Project Improvement Plan" in improve_resp.answer
    assert len(improve_resp.suggested_followups) >= 1


def test_repo_assistant_explains_non_python_repo_from_readme_and_files(tmp_path: Path) -> None:
    repo_dir = tmp_path / "HospitalDemo"
    _write(
        repo_dir / "README.md",
        """\
# Hospital Management System
Microservices application built with Java 17 Spring Boot and React for patient appointments and doctor scheduling.
""",
    )
    _write(
        repo_dir / "CreateAdmin.java",
        """\
public class CreateAdmin {
    public static void main(String[] args) {
        System.out.println("Creating default hospital admin user");
    }
}
""",
    )
    _write(repo_dir / "docker-compose.yml", "services:\n  postgres:\n    image: postgres:16\n")

    settings = get_settings(data_dir=tmp_path / "data", gemini_api_key=None)
    service = RepoMindService(settings)
    repo = service.register_local_repository(repo_dir)
    service.index_repository(repo.id)

    resp = service.ask_assistant(
        AssistantRequest(
            repository_id=repo.id,
            question="Can you please explain what exactly this project does?",
        )
    )
    assert "Hospital Management System" in resp.answer
    assert "CreateAdmin.java" in resp.answer
    assert resp.findings == []
    assert "Add Unit/Integration Tests" not in resp.answer
