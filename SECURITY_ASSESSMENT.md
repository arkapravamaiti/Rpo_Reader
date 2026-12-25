# RepoMind Security Assessment

**Date:** 2026-12-25  
**Target Deployment Profile:** Single-user local or private self-hosted deployment.

| ID | Severity | Area | Status | Notes |
| --- | --- | --- | --- | --- |
| `SEC-07` | High (P0) | `/api/repositories/{id}/source` secret file exposure | **RESOLVED** | `services.py:get_source_snippet()` now blocks `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa`, `credentials.json`, etc. with HTTP `403`. |
| `SEC-08` | Medium (P1) | Missing HTTP security headers | **RESOLVED** | FastAPI middleware sets `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`. |
| `SEC-09` | Medium (P1) | Gemini prompt injection & API key error leaks | **MITIGATED** | `<UNTRUSTED_REPOSITORY_DATA>` XML fence escaping + `REPO_MIND_SYSTEM_INSTRUCTION` + `redact_sensitive_error()`. |
| `SEC-10` | Medium (P1) | Read-only text search secret exposure | **RESOLVED** | `text_search_repository()` skips sensitive filenames, binaries, and files > 1 MiB. |
| `SEC-01` | High (if public) | Unauthenticated API when bound to `0.0.0.0` | **OPEN (ACCEPTED for single-user local)** | Do NOT expose port `8000` directly to the public internet without a reverse proxy adding TLS + auth (e.g., Caddy/nginx basic/OIDC). |
| `SEC-02` | Medium | Unrestricted HTTPS Git clone hostnames | **OPEN (DEFERRED)** | Restrict allowed clone hosts/SSRF protections before multi-tenant deployment. |
| `SEC-11` | Low | Container non-root hardening | **RESOLVED** | `backend/Dockerfile` runs as non-root `repomind` user; `frontend/Dockerfile` uses multi-stage static `nginx:1.27-alpine`. |
