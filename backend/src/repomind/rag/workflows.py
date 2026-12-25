"""Static evidence-backed engineering workflow helpers for RepoMind Phase 5."""

from __future__ import annotations

import re
from pathlib import Path

from repomind.contracts import ValidatedCitation

_SECURITY_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("unsafe_deserialization", re.compile(r"\b(?:pickle\.loads?|yaml\.load\(|eval\(|exec\()"), "Dynamic code execution or unsafe deserialization pattern — verify input trust boundary."),
    ("sql_construction", re.compile(r"execute\(\s*f[\"']|\.execute\([^)]*\+\s*"), "Possible string-interpolated SQL query — confirm parameterized bindings are used."),
    ("shell_execution", re.compile(r"subprocess\.(?:Popen|run|call)\([^)]*shell\s*=\s*True"), "Subprocess invocation with shell=True — verify command arguments are strictly controlled."),
    ("file_access", re.compile(r"\bopen\(|read_text\(|read_bytes\("), "Direct filesystem access — confirm path normalization and traversal containment."),
    ("external_network", re.compile(r"\b(?:urllib\.request|requests\.(?:get|post|put|delete)|httpx\.)"), "Outbound HTTP request — verify URL allowlisting, timeouts, and SSRF controls."),
    ("secret_reference", re.compile(r"(?:API_KEY|SECRET_KEY|PASSWORD|ACCESS_TOKEN)\s*="), "Sensitive configuration reference — confirm values are loaded from environment/secret storage, not hardcoded."),
    ("auth_logic", re.compile(r"\b(?:authenticate|authorize|jwt|bearer|oauth|permission|login)\b", re.IGNORECASE), "Authentication/authorization logic — review enforcement coverage on protected routes."),
]


def scan_security_leads(
    *,
    repo_root: Path,
    indexed_files: list[str],
    snapshot_id: str | None,
    limit: int = 24,
) -> tuple[list[dict[str, str | int]], list[ValidatedCitation]]:
    """Run read-only static pattern scan returning investigation leads (never unverified CVEs)."""
    root_resolved = repo_root.resolve()
    leads: list[dict[str, str | int]] = []
    citations: list[ValidatedCitation] = []

    for rel_path in indexed_files:
        norm = rel_path.replace("\\", "/")
        lower = norm.lower()
        if lower.startswith("tests/") or "/tests/" in f"/{lower}":
            continue
        if not lower.endswith((".py", ".ts", ".tsx", ".js", ".jsx")):
            continue
        name = Path(norm).name.lower()
        if name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key")):
            continue

        disk = (root_resolved / Path(norm)).resolve()
        if not disk.is_relative_to(root_resolved) or not disk.is_file():
            continue
        try:
            text = disk.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue

        for line_no, line in enumerate(text.splitlines(), start=1):
            for category, regex, note in _SECURITY_PATTERNS:
                if regex.search(line):
                    leads.append(
                        {
                            "category": category,
                            "file_path": norm,
                            "line": line_no,
                            "snippet": line.strip()[:160],
                            "note": note,
                        }
                    )
                    citations.append(
                        ValidatedCitation(
                            file_path=norm,
                            start_line=line_no,
                            end_line=line_no,
                            evidence_type="SOURCE",
                            retrieval_source="security_scan",
                            snapshot_id=snapshot_id,
                            verified=True,
                        )
                    )
                    if len(leads) >= limit:
                        return leads, citations
                    break

    return leads, citations


def workflow_format_instructions(workflow: str) -> str:
    """Return structured output guidance tailored to each Phase 5 workflow."""
    templates = {
        "explain_code": (
            "Structure your answer with sections: **Purpose**, **Inputs**, **Outputs**, "
            "**Main Logic**, **Dependencies**, **Error Handling**, **Edge Cases**, and **Evidence**."
        ),
        "trace_flow": (
            "Structure your answer with sections: **Entry Point**, **Callers**, **Downstream Calls**, "
            "**Data Passed**, **Limitations** (explicitly note static call graph vs runtime execution), and **Evidence**."
        ),
        "architecture": (
            "Structure your answer with sections: **Main Components**, **Responsibilities**, "
            "**Dependencies & Communication Paths**, **Potential Bottlenecks**, and **Evidence**."
        ),
        "bug_investigation": (
            "Structure your answer with sections: **Reported Symptom**, **Relevant Files & Symbols**, "
            "**Evidence-Backed Possible Causes**, **Missing Evidence**, and **Investigation Steps**."
        ),
        "change_impact": (
            "Structure your answer with sections: **Target Component**, **Direct Dependents (L1)**, "
            "**Indirect Dependents (L2+)**, **Affected Files**, **Risk Classification**, and **Evidence**."
        ),
        "security_investigation": (
            "Report static pattern matches strictly as **Investigation Leads** (NOT confirmed vulnerabilities). "
            "Include sections: **Investigation Leads**, **Trust Boundaries to Verify**, and **Evidence**."
        ),
        "snapshot_comparison": (
            "Compare only the two valid snapshots of the SAME repository. Summarize **Added/Removed/Modified Symbols**, "
            "**Dependency Changes**, **Behavioral Notes Supported by Source**, and **Evidence**."
        ),
    }
    return templates.get(
        workflow,
        "Provide a clear, evidence-backed answer separating Verified Facts, Static Inferences, and Unknowns, citing exact file paths and line numbers.",
    )


def followups_for_workflow(workflow: str) -> list[str]:
    """Return contextual follow-up suggestions for a workflow."""
    mapping = {
        "explain_code": [
            "Trace the static call flow of this symbol.",
            "What could break if I modify this symbol?",
            "Which tests cover this symbol?",
        ],
        "trace_flow": [
            "Explain the main dependencies in this call path.",
            "Are there any error-handling or security leads along this path?",
            "What is missing from static analysis here?",
        ],
        "architecture": [
            "Are there any circular dependencies or tightly coupled modules?",
            "Where is database connectivity configured?",
            "Summarize the API request flow between frontend and backend.",
        ],
        "bug_investigation": [
            "Show callers and blast radius of the suspected symbol.",
            "Compare this file against the previous snapshot.",
            "Which tests touch the affected code path?",
        ],
        "change_impact": [
            "Which tests should be run for this change?",
            "Trace the upstream callers of this component.",
            "Explain the core logic of the impacted module.",
        ],
        "security_investigation": [
            "How is authentication or path traversal validation handled?",
            "Where are external network requests or subprocess calls made?",
            "Which secrets or environment variables are referenced?",
        ],
        "snapshot_comparison": [
            "Which symbols were added or removed between snapshots?",
            "What dependency edges changed between snapshots?",
            "Explain the impact of the modified modules.",
        ],
    }
    return mapping.get(
        workflow,
        [
            "Explain the overall architecture of this repository.",
            "Trace the API flow from backend route to storage.",
            "Run a security investigation lead scan.",
        ],
    )
