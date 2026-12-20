"""Automated Phase 1 cybersecurity regression tests."""

import asyncio
import hashlib
import importlib.util
import json
import os
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core.store import Store, validated_table
from backend.extraction.providers import CompatibleProvider
from backend.main import create_app
from backend.retrieval import semantic_model
from backend.sources import math_html
from backend.sources.zotero import ZoteroClient

ROOT = Path(__file__).resolve().parents[1]


def _make_pdf_bytes() -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "Theorem 1. Every bounded monotone sequence converges.")
        return pdf.tobytes()


def test_h1_production_host_origin_and_fetch_metadata_enforcement(tmp_path):
    app = create_app(tmp_path / "data", allow_test_host=False)
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # Non-loopback and testserver hosts must be rejected when allow_test_host=False.
    assert client.get("/api/health", headers={"Host": "testserver"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "evil.com"}).status_code == 403

    # Missing Origin on state-changing API calls must fail in production mode.
    assert (
        client.post(
            "/api/projects",
            headers={"Host": "127.0.0.1:8000"},
            json={"name": "No origin"},
        ).status_code
        == 403
    )

    # Scheme mismatch on Origin must fail.
    assert (
        client.post(
            "/api/projects",
            headers={"Host": "127.0.0.1:8000", "Origin": "https://127.0.0.1:8000"},
            json={"name": "Scheme mismatch"},
        ).status_code
        == 403
    )

    # Sec-Fetch-Site cross-site / same-site must be rejected on /api/*.
    assert (
        client.get(
            "/api/export",
            headers={"Host": "127.0.0.1:8000", "Sec-Fetch-Site": "cross-site"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/projects",
            headers={
                "Host": "127.0.0.1:8000",
                "Origin": "http://127.0.0.1:8000",
                "Sec-Fetch-Site": "same-site",
            },
            json={"name": "Cross site"},
        ).status_code
        == 403
    )

    # Exact matching same-origin request succeeds.
    ok = client.post(
        "/api/projects",
        headers={
            "Host": "127.0.0.1:8000",
            "Origin": "http://127.0.0.1:8000",
            "Sec-Fetch-Site": "same-origin",
        },
        json={"name": "Valid local project"},
    )
    assert ok.status_code == 201


def test_h2_l2_security_headers_pdf_sandbox_and_docs_disabled_by_default(tmp_path):
    app = create_app(tmp_path / "data")
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "no-referrer"
    assert health.headers["cross-origin-opener-policy"] == "same-origin"
    assert health.headers["cross-origin-resource-policy"] == "same-origin"
    assert "camera=()" in health.headers["permissions-policy"]
    csp = health.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "'unsafe-eval'" not in csp

    # Swagger/OpenAPI endpoints are disabled by default.
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    doc = client.post(
        "/api/documents",
        files={"file": ("sample.pdf", _make_pdf_bytes(), "application/pdf")},
    ).json()
    pdf_resp = client.get(f"/api/documents/{doc['id']}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-security-policy"] == "sandbox"
    assert pdf_resp.headers["content-disposition"] == 'inline; filename="document.pdf"'


def test_h3_store_enforces_private_permissions_on_workspace_db_and_pdfs(tmp_path):
    root = tmp_path / "private-ws"
    root.mkdir(mode=0o755)
    os.chmod(root, 0o755)  # noqa: S103
    docs_dir = root / "documents"
    docs_dir.mkdir(mode=0o755)
    os.chmod(docs_dir, 0o755)  # noqa: S103

    store = Store(root)
    assert (root.stat().st_mode & 0o777) == 0o700
    assert (docs_dir.stat().st_mode & 0o777) == 0o700
    assert ((root / "knowledge.sqlite").stat().st_mode & 0o777) == 0o600

    client = TestClient(create_app(root))
    doc = client.post(
        "/api/documents",
        files={"file": ("paper.pdf", _make_pdf_bytes(), "application/pdf")},
    ).json()
    pdf_path = store.root / "documents" / f"{doc['id']}.pdf"
    assert (pdf_path.stat().st_mode & 0o777) == 0o600


def test_h4_m2_outbound_provider_ssrf_proxy_window_and_response_caps(monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL", "mock-model")
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:8000/v1")
    with pytest.raises(ValueError, match="Axiom or local Zotero"):
        CompatibleProvider()

    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:23119/v1")
    with pytest.raises(ValueError, match="Axiom or local Zotero"):
        CompatibleProvider()

    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:1234/v1")
    provider = CompatibleProvider()

    captured_kwargs = {}
    real_client = httpx.Client

    def oversized_handler(request):
        return httpx.Response(200, content=b"x" * (8 * 1024 * 1024 + 10))

    def fake_client(**kw):
        captured_kwargs.update(kw)
        return real_client(transport=httpx.MockTransport(oversized_handler), **kw)

    monkeypatch.setattr("backend.extraction.providers.httpx.Client", fake_client)
    with pytest.raises(ValueError, match="8 MiB"):
        provider._chat([{"role": "user", "content": "hi"}], strict=True)
    assert captured_kwargs["trust_env"] is False
    assert captured_kwargs["follow_redirects"] is False

    # Window cap blocks excessive multi-window chunked LLM runs.
    many_passages = [{"id": f"p{i}", "page": i + 1, "text": "x" * 1000} for i in range(30)]
    with pytest.raises(ValueError, match="window limit"):
        provider.extract_chunked(many_passages, max_chars=900)


def test_h4_zotero_symlink_traversal_root_containment_and_magic_bytes(tmp_path):
    allowed_dir = tmp_path / "Zotero" / "storage"
    allowed_dir.mkdir(parents=True)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()

    valid_pdf = allowed_dir / "paper.pdf"
    valid_pdf.write_bytes(_make_pdf_bytes())
    outside_pdf = outside_dir / "secret.pdf"
    outside_pdf.write_bytes(_make_pdf_bytes())
    sym_pdf = allowed_dir / "sym.pdf"
    sym_pdf.symlink_to(outside_pdf)
    bad_magic_pdf = allowed_dir / "fake.pdf"
    bad_magic_pdf.write_bytes(b"NOT A REAL PDF")

    target_url = {"val": valid_pdf.as_uri()}

    def handler(request):
        return httpx.Response(302, headers={"Location": target_url["val"]})

    with ZoteroClient(transport=httpx.MockTransport(handler), allowed_roots=[allowed_dir]) as client:
        data, name = client.attachment_bytes("users/0", "ITEM0001")
        assert data.startswith(b"%PDF-") and name == "paper.pdf"

        target_url["val"] = sym_pdf.as_uri()
        with pytest.raises(Exception) as exc_sym:
            client.attachment_bytes("users/0", "ITEM0001")
        assert getattr(exc_sym.value, "status_code", None) == 422

        target_url["val"] = outside_pdf.as_uri()
        with pytest.raises(Exception) as exc_out:
            client.attachment_bytes("users/0", "ITEM0001")
        assert getattr(exc_out.value, "status_code", None) == 422

        target_url["val"] = bad_magic_pdf.as_uri()
        with pytest.raises(Exception) as exc_magic:
            client.attachment_bytes("users/0", "ITEM0001")
        assert getattr(exc_magic.value, "status_code", None) == 422


def test_h4_math_html_arxiv_id_and_hf_redirect_allowlist(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="Invalid versioned arXiv"):
        math_html.download_source("2301.12345v1/../../etc/passwd")
    with pytest.raises(ValueError, match="Invalid versioned arXiv"):
        math_html.download_source("arXiv:2301.12345v1")

    # Semantic model download must reject redirects to untrusted external hosts.
    monkeypatch.setattr(
        semantic_model,
        "architecture_asset",
        lambda: SimpleNamespace(
            name="model.onnx", path="onnx/model.onnx", size=100, sha256="0" * 64, valid=lambda _d: False
        ),
    )
    monkeypatch.setattr(
        semantic_model,
        "TOKENIZER",
        SimpleNamespace(
            name="tokenizer.json", path="tokenizer.json", size=100, sha256="0" * 64, valid=lambda _d: True
        ),
    )

    real_client = httpx.Client

    def evil_redirect(request):
        return httpx.Response(302, headers={"Location": "https://evil.example.com/payload.onnx"})

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(evil_redirect), **kw),
    )
    with pytest.raises(semantic_model.SemanticUnavailable, match="unsafe redirect"):
        semantic_model.install_model(tmp_path / "models")


def test_m2_global_body_size_limit_rejects_large_json_payloads(tmp_path):
    app = create_app(tmp_path / "data")
    client = TestClient(app)
    huge_payload = json.dumps({"name": "x" * (2 * 1024 * 1024 + 50)})
    resp = client.post(
        "/api/projects",
        content=huge_payload,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413


def test_m4_backup_restore_single_pass_and_service_atomic_write(tmp_path):
    spec_backup = importlib.util.spec_from_file_location(
        "axiom_backup_cli_sec", ROOT / "scripts/ops/backup_workspace.py"
    )
    backup_cli = importlib.util.module_from_spec(spec_backup)
    spec_backup.loader.exec_module(backup_cli)

    bad_zip = tmp_path / "tampered.zip"
    payload = b"SQLite format 3\x00"
    manifest = {
        "format": "axiom-workspace-backup",
        "version": 1,
        "created_at": "2026-12-01T00:00:00Z",
        "counts": {},
        "files": {
            "knowledge.sqlite": {
                "bytes": len(payload),
                "sha256": hashlib.sha256(b"different").hexdigest(),
            }
        },
    }
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("knowledge.sqlite", payload)
        zf.writestr("manifest.json", json.dumps(manifest))

    dest = tmp_path / "restored"
    with pytest.raises(ValueError, match="checksum failed"):
        backup_cli.extract_verified(bad_zip, dest)
    assert not dest.exists()

    spec_svc = importlib.util.spec_from_file_location(
        "axiom_service_cli_sec", ROOT / "scripts/macos/service.py"
    )
    svc = importlib.util.module_from_spec(spec_svc)
    spec_svc.loader.exec_module(svc)
    secret_file = tmp_path / "secret.env"
    svc.atomic_write(secret_file, b"KEY=val\n")
    assert (secret_file.stat().st_mode & 0o777) == 0o600


def test_l1_l3_sql_allowlist_and_project_docs_relative_links():
    assert validated_table("nodes") == "nodes"
    with pytest.raises(ValueError, match="Disallowed SQL table"):
        validated_table("nodes; DROP TABLE nodes")

    for doc in ("PROJECT/DECISIONS.md", "PROJECT/ISSUES.md", "SECURITY.md"):
        assert re.search(r"file:///Users/", (ROOT / doc).read_text(encoding="utf-8")) is None


def test_h1_phase2_session_auth_tokens_cookies_csrf_and_rotation(tmp_path):
    from backend.core.auth import AUTH_FILE_NAME, rotate_auth_token

    data_dir = tmp_path / "data"
    app = create_app(data_dir, allow_test_host=False, require_auth=True)
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    token_file = data_dir / AUTH_FILE_NAME
    assert token_file.is_file()
    assert (token_file.stat().st_mode & 0o777) == 0o600
    token = token_file.read_text(encoding="utf-8").strip()

    # Spoofed same-origin browser headers alone must not bypass local auth.
    spoofed = {
        "Host": "127.0.0.1:8000",
        "Origin": "http://127.0.0.1:8000",
        "Sec-Fetch-Site": "same-origin",
    }
    assert client.get("/api/health", headers=spoofed).status_code == 401
    assert client.get("/api/export", headers=spoofed).status_code == 401
    assert client.post("/api/projects", headers=spoofed, json={"name": "Blocked"}).status_code == 401

    status = client.get("/api/auth/status", headers=spoofed)
    assert status.status_code == 200
    assert status.json() == {"auth_required": True, "authenticated": False}
    assert status.headers.get("cache-control") == "no-store"

    # Direct token headers work for CLI/service scripts without Origin.
    assert (
        client.get("/api/health", headers={"Host": "127.0.0.1:8000", "X-Axiom-Token": "wrong"}).status_code
        == 401
    )
    assert (
        client.get("/api/health", headers={"Host": "127.0.0.1:8000", "X-Axiom-Token": token}).status_code
        == 200
    )
    created = client.post(
        "/api/projects",
        headers={"Host": "127.0.0.1:8000", "Authorization": f"Bearer {token}"},
        json={"name": "CLI Auth Project"},
    )
    assert created.status_code == 201

    # Browser login issues HttpOnly session cookie + non-HttpOnly CSRF cookie.
    bad_login = client.post("/api/auth/session", headers=spoofed, json={"token": "wrong-token"})
    assert bad_login.status_code == 401

    login = client.post("/api/auth/session", headers=spoofed, json={"token": token})
    assert login.status_code == 200
    assert login.json() == {"authenticated": True}
    set_cookie_header = " ".join(login.headers.get_list("set-cookie"))
    assert "axiom_session=" in set_cookie_header and "HttpOnly" in set_cookie_header
    assert "axiom_csrf=" in set_cookie_header
    csrf_cookie = client.cookies.get("axiom_csrf")
    assert csrf_cookie

    # Authenticated reads succeed with session cookie, while writes enforce X-Axiom-CSRF.
    assert client.get("/api/health", headers=spoofed).status_code == 200
    assert client.get("/api/export", headers=spoofed).status_code == 200
    assert client.post("/api/projects", headers=spoofed, json={"name": "No CSRF"}).status_code == 403
    assert (
        client.post(
            "/api/projects",
            headers={**spoofed, "X-Axiom-CSRF": "wrong-csrf"},
            json={"name": "Wrong CSRF"},
        ).status_code
        == 403
    )
    ok_write = client.post(
        "/api/projects",
        headers={**spoofed, "X-Axiom-CSRF": csrf_cookie},
        json={"name": "Browser CSRF Project"},
    )
    assert ok_write.status_code == 201

    # Logout invalidates client cookies.
    assert (
        client.post(
            "/api/auth/logout",
            headers={**spoofed, "X-Axiom-CSRF": csrf_cookie},
        ).status_code
        == 200
    )
    assert client.get("/api/health", headers=spoofed).status_code == 401

    # Rotating the master token invalidates previously issued cookies and tokens.
    relogin = client.post("/api/auth/session", headers=spoofed, json={"token": token})
    assert relogin.status_code == 200
    new_token = rotate_auth_token(data_dir)
    assert new_token != token
    restarted_app = create_app(data_dir, allow_test_host=False, require_auth=True)
    restarted_client = TestClient(restarted_app, base_url="http://127.0.0.1:8000")
    restarted_client.cookies.update(client.cookies)
    assert restarted_client.get("/api/health", headers=spoofed).status_code == 401
    assert (
        restarted_client.get(
            "/api/health",
            headers={"Host": "127.0.0.1:8000", "X-Axiom-Token": token},
        ).status_code
        == 401
    )
    assert (
        restarted_client.get(
            "/api/health",
            headers={"Host": "127.0.0.1:8000", "X-Axiom-Token": new_token},
        ).status_code
        == 200
    )


def test_h3_phase2_keychain_helpers_and_service_migration(tmp_path, monkeypatch):
    from backend.core import secrets as core_secrets

    calls: list[dict] = []
    keychain_store: dict[tuple[str, str], str] = {}

    def fake_run(cmd, *, input=None, capture_output=True, text=True, check=False, timeout=5):
        calls.append({"cmd": cmd, "input": input})
        if cmd[1] == "-i":
            line = (input or "").strip()
            parts = line.split()
            svc = parts[parts.index("-s") + 1]
            acct = parts[parts.index("-a") + 1]
            hex_val = parts[parts.index("-X") + 1]
            keychain_store[(svc, acct)] = bytes.fromhex(hex_val).decode("utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if cmd[1] == "find-generic-password":
            svc = cmd[cmd.index("-s") + 1]
            acct = cmd[cmd.index("-a") + 1]
            if (svc, acct) in keychain_store:
                return SimpleNamespace(returncode=0, stdout=keychain_store[(svc, acct)] + "\n", stderr="")
            return SimpleNamespace(
                returncode=44, stdout="", stderr="SecKeychainSearchCopyNext: item not found"
            )
        if cmd[1] == "delete-generic-password":
            svc = cmd[cmd.index("-s") + 1]
            acct = cmd[cmd.index("-a") + 1]
            removed = keychain_store.pop((svc, acct), None) is not None
            return SimpleNamespace(returncode=0 if removed else 44, stdout="", stderr="")
        raise AssertionError(f"Unexpected security command: {cmd}")

    monkeypatch.setattr(core_secrets, "keychain_supported", lambda: True)
    monkeypatch.setattr(core_secrets.subprocess, "run", fake_run)

    sample_api_key = "sk-test-keychain-!@#"  # noqa: S105
    core_secrets.set_keychain_secret(sample_api_key)
    assert calls and calls[-1]["cmd"] == ["/usr/bin/security", "-i"]
    assert all(sample_api_key not in arg for arg in calls[-1]["cmd"])
    assert sample_api_key.encode("utf-8").hex() in (calls[-1]["input"] or "")
    assert core_secrets.get_keychain_secret() == sample_api_key

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("AXIOM_MODEL_API_KEY", raising=False)
    assert core_secrets.resolve_model_api_key() == sample_api_key
    assert core_secrets.model_api_key_source() == "keychain"

    monkeypatch.setenv("AXIOM_MODEL", "mock-model")
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:1234/v1")
    provider = CompatibleProvider()
    assert provider.key == sample_api_key

    monkeypatch.setenv("AXIOM_MODEL_API_KEY", "env-override-key")
    assert core_secrets.resolve_model_api_key() == "env-override-key"
    assert core_secrets.model_api_key_source() == "env"

    assert core_secrets.delete_keychain_secret() is True
    assert core_secrets.get_keychain_secret() is None

    # Verify service.py migrate_api_key moves plaintext .env secrets into Keychain cleanly.
    spec_svc = importlib.util.spec_from_file_location(
        "axiom_service_cli_phase2", ROOT / "scripts/macos/service.py"
    )
    svc = importlib.util.module_from_spec(spec_svc)
    spec_svc.loader.exec_module(svc)

    home = tmp_path / "home"
    locations = svc.Locations(home)
    locations.config.parent.mkdir(parents=True, mode=0o700)
    locations.config.write_text("AXIOM_MODEL=gpt-test\nAXIOM_MODEL_API_KEY=migrated-secret-xyz\n")
    os.chmod(locations.config, 0o600)

    result = svc.migrate_api_key(locations)
    assert result == {
        "migrated": True,
        "stored": "keychain",
        "env_cleaned": True,
        "source_env_cleaned": False,
    }
    assert core_secrets.get_keychain_secret() == "migrated-secret-xyz"
    assert "migrated-secret-xyz" not in locations.config.read_text(encoding="utf-8")
    assert "AXIOM_MODEL_API_KEY" not in locations.config.read_text(encoding="utf-8")
    assert (locations.config.stat().st_mode & 0o777) == 0o600

    # Legacy checkout .env with permissive 0o644 mode is tightened and warned unless clean_source=True.
    source_dir = tmp_path / "checkout"
    source_dir.mkdir(mode=0o755)
    source_env = source_dir / ".env"
    source_env.write_text("AXIOM_MODEL=gpt-test\nAXIOM_MODEL_API_KEY=legacy-checkout-key\n", encoding="utf-8")
    os.chmod(source_env, 0o644)

    warned = svc.migrate_api_key(locations, source=source_dir)
    assert warned["migrated"] is True
    assert warned["source_env_cleaned"] is False
    assert "warning" in warned
    assert (source_env.stat().st_mode & 0o777) == 0o600

    cleaned = svc.migrate_api_key(locations, source=source_dir, clean_source=True)
    assert cleaned == {
        "migrated": True,
        "stored": "keychain",
        "env_cleaned": False,
        "source_env_cleaned": True,
    }
    assert "legacy-checkout-key" not in source_env.read_text(encoding="utf-8")
    assert "AXIOM_MODEL_API_KEY" not in source_env.read_text(encoding="utf-8")
    assert (source_env.stat().st_mode & 0o777) == 0o600


def test_l4_phase2_uvicorn_access_log_redacts_query_strings(tmp_path):
    import logging

    from backend.run import RedactQueryStringFilter, console_log_configuration, log_configuration

    log_filter = RedactQueryStringFilter()
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:54321", "GET", "/api/graph?q=secret+physics+query&limit=50", "1.1", 200),
        exc_info=None,
    )
    assert log_filter.filter(record) is True
    formatted = record.getMessage()
    assert "/api/graph?<redacted>" in formatted
    assert "secret" not in formatted and "physics" not in formatted

    raw_record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='127.0.0.1 - "GET /api/documents/abc/analysis/search?q=sensitive HTTP/1.1" 200',
        args=(),
        exc_info=None,
    )
    assert log_filter.filter(raw_record) is True
    assert "/api/documents/abc/analysis/search?<redacted>" in raw_record.getMessage()
    assert "sensitive" not in raw_record.getMessage()

    file_cfg = log_configuration(tmp_path / "logs")
    assert "redact_query" in file_cfg["filters"]
    assert "redact_query" in file_cfg["loggers"]["uvicorn.access"]["filters"]

    console_cfg = console_log_configuration()
    assert "redact_query" in console_cfg["filters"]
    assert "redact_query" in console_cfg["loggers"]["uvicorn.access"]["filters"]


def test_g2_body_limit_multipart_spoof_delete_and_chunked_streaming(tmp_path):
    app = create_app(tmp_path / "data", allow_test_host=False, require_auth=False)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    local_headers = {"Host": "127.0.0.1:8000", "Origin": "http://127.0.0.1:8000"}

    # Spoofing Content-Type: multipart/form-data on non-upload routes must still hit the 2 MiB limit.
    oversized = b"x" * (2 * 1024 * 1024 + 64)
    spoofed_multipart = client.post(
        "/api/projects",
        headers={**local_headers, "Content-Type": "multipart/form-data; boundary=----axiom"},
        content=oversized,
    )
    assert spoofed_multipart.status_code == 413

    # Oversized DELETE JSON bodies are rejected before reaching handlers.
    oversized_delete = client.request(
        "DELETE",
        "/api/projects/nonexistent-project",
        headers={**local_headers, "Content-Type": "application/json"},
        content=b'{"pad":"' + b"a" * (2 * 1024 * 1024) + b'"}',
    )
    assert oversized_delete.status_code == 413

    # Real chunked streaming without Content-Length is bounded incrementally at 2 MiB.
    async def run_chunked_stream() -> int:
        async def chunk_gen():
            for _ in range(33):
                yield b"c" * (64 * 1024)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as async_client:
            res = await async_client.post(
                "/api/projects",
                headers={**local_headers, "Content-Type": "application/json"},
                content=chunk_gen(),
            )
            return res.status_code

    assert asyncio.run(run_chunked_stream()) == 413

    # Legitimate POST /api/documents multipart uploads above 2 MiB (and under 26 MiB) are not 413-rejected.
    project = client.post("/api/projects", headers=local_headers, json={"name": "Upload Cap"}).json()
    medium_pdf_like = client.post(
        "/api/documents",
        headers=local_headers,
        data={"project_id": project["id"]},
        files={"file": ("medium.txt", b"theorem\n" * (300 * 1024), "text/plain")},
    )
    assert medium_pdf_like.status_code != 413


def test_g3_logout_csrf_revocation_ttl_bootstrap_launcher_minlen_and_rate_limit(tmp_path, monkeypatch):
    from backend.core.auth import (
        AUTH_FILE_NAME,
        SESSION_COOKIE_NAME,
        issue_session_cookies,
        read_auth_token,
        verify_session_cookie,
    )

    data_dir = tmp_path / "data"
    app = create_app(data_dir, allow_test_host=False, require_auth=True)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    master_token = (data_dir / AUTH_FILE_NAME).read_text(encoding="utf-8").strip()
    spoofed = {
        "Host": "127.0.0.1:8000",
        "Origin": "http://127.0.0.1:8000",
        "Sec-Fetch-Site": "same-origin",
    }

    # Bootstrap requires master header token; cookie sessions alone are forbidden (403).
    assert client.post("/api/auth/session", headers=spoofed, json={"token": master_token}).status_code == 200
    saved_session = client.cookies.get(SESSION_COOKIE_NAME)
    saved_csrf = client.cookies.get("axiom_csrf")
    assert saved_session and saved_csrf
    assert (
        client.post("/api/auth/bootstrap", headers={**spoofed, "X-Axiom-CSRF": saved_csrf}).status_code == 403
    )

    # Logout without CSRF fails closed (403); valid CSRF logout revokes the saved session server-side.
    assert client.post("/api/auth/logout", headers=spoofed).status_code == 403
    assert client.post("/api/auth/logout", headers={**spoofed, "X-Axiom-CSRF": saved_csrf}).status_code == 200

    replayed = TestClient(app, base_url="http://127.0.0.1:8000")
    replayed.cookies.set(SESSION_COOKIE_NAME, saved_session)
    assert replayed.get("/api/health", headers=spoofed).status_code == 401

    # Expired signed session cookies are rejected even without revocation.
    expired_cookie, _ = issue_session_cookies(master_token, ttl_seconds=10, now=1_700_000_000)
    assert verify_session_cookie(master_token, expired_cookie, now=1_700_000_011) is None
    replayed.cookies.set(SESSION_COOKIE_NAME, expired_cookie)
    assert replayed.get("/api/health", headers=spoofed).status_code == 401

    # Single-use bootstrap code exchanges once via /api/auth/session and cannot be replayed.
    bootstrap_res = client.post(
        "/api/auth/bootstrap",
        headers={"Host": "127.0.0.1:8000", "X-Axiom-Token": master_token},
    )
    assert bootstrap_res.status_code == 200
    bootstrap_code = bootstrap_res.json()["code"]
    assert bootstrap_code != master_token
    first_exchange = client.post("/api/auth/session", headers=spoofed, json={"token": bootstrap_code})
    assert first_exchange.status_code == 200
    second_exchange = client.post("/api/auth/session", headers=spoofed, json={"token": bootstrap_code})
    assert second_exchange.status_code == 401

    # Failed /api/auth/session attempts trigger 429 throttling with Retry-After after 5 failures.
    fresh_app = create_app(tmp_path / "data_rl", allow_test_host=False, require_auth=True)
    rl_client = TestClient(fresh_app, base_url="http://127.0.0.1:8000")
    for _ in range(5):
        failed = rl_client.post("/api/auth/session", headers=spoofed, json={"token": "wrong-attempt-0000"})
        assert failed.status_code == 401
    throttled = rl_client.post("/api/auth/session", headers=spoofed, json={"token": "wrong-attempt-0000"})
    assert throttled.status_code == 429
    assert int(throttled.headers["Retry-After"]) >= 1

    # Short AXIOM_AUTH_TOKEN (< 16 chars) fails closed.
    monkeypatch.setenv("AXIOM_AUTH_TOKEN", "too-short")
    with pytest.raises(ValueError, match="at least 16 characters"):
        read_auth_token(tmp_path / "short_env")
    monkeypatch.delenv("AXIOM_AUTH_TOKEN", raising=False)

    # Launcher.m strips URL fragments and redacts #axiom_token= from fallback error alerts.
    launcher_src = (ROOT / "scripts/macos/Launcher.m").read_text(encoding="utf-8")
    assert "displayComponents.fragment = nil" in launcher_src
    assert "#axiom_token=[redacted]" in launcher_src


def test_g5_loopback_ipaddress_blocks_127_and_ipv4_mapped_local_ports(monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL", "mock-model")
    monkeypatch.setenv("AXIOM_MODEL_API_KEY", "test-key")
    for blocked in (
        "http://127.0.0.2:8000/v1",
        "http://127.0.0.2:23119/v1",
        "http://[::ffff:127.0.0.1]:8000/v1",
        "http://[::ffff:127.0.0.1]:23119/v1",
        "http://sub.localhost:8000/v1",
    ):
        monkeypatch.setenv("AXIOM_MODEL_BASE_URL", blocked)
        with pytest.raises(ValueError, match="Axiom or local Zotero"):
            CompatibleProvider()

    for allowed in ("http://127.0.0.2:1234/v1", "http://[::ffff:127.0.0.1]:1234/v1"):
        monkeypatch.setenv("AXIOM_MODEL_BASE_URL", allowed)
        provider = CompatibleProvider()
        assert provider.base == allowed


def test_m2_phase3_pdf_worker_isolation_env_scrubbing_and_pixel_cap(tmp_path, monkeypatch):
    import io

    from backend.core.pdf_worker import (
        MAX_RENDER_PIXELS,
        compute_clamped_scale,
        run_render_page,
        scrubbed_worker_env,
    )

    for rel in (
        "backend/core/parsing.py",
        "backend/api/documents.py",
        "backend/sources/math_html.py",
    ):
        lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
        assert not any(line.startswith("import pymupdf") or line.startswith("from pymupdf") for line in lines)

    monkeypatch.setenv("AXIOM_MODEL_API_KEY", "secret-model-key")  # noqa: S105
    monkeypatch.setenv("AXIOM_AUTH_TOKEN", "secret-auth-token-0001")  # noqa: S105
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9999")
    worker_env = scrubbed_worker_env()
    assert "AXIOM_MODEL_API_KEY" not in worker_env
    assert "AXIOM_AUTH_TOKEN" not in worker_env
    assert "HTTP_PROXY" not in worker_env
    assert worker_env["PYTHONNOUSERSITE"] == "1"

    clamped = compute_clamped_scale(6000.0, 6000.0, requested_scale=1.5)
    assert clamped < 1.5
    assert (6000.0 * clamped) * (6000.0 * clamped) <= MAX_RENDER_PIXELS

    oversized_pdf = tmp_path / "oversized.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=6000, height=6000)
        page.insert_text((100, 100), "Oversized theorem canvas")
        pdf.save(oversized_pdf)

    png_bytes = run_render_page(oversized_pdf, 1, scale=1.5)
    with pymupdf.open(stream=io.BytesIO(png_bytes), filetype="png") as rendered:
        rect = rendered[0].rect
        assert int(rect.width) * int(rect.height) <= MAX_RENDER_PIXELS


def test_m2_pdf_worker_isolates_mupdf_stdout_noise(tmp_path):
    from backend.core.pdf_worker import run_detect_arxiv_id, run_parse_pdf, run_render_page

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Theorem 1. P versus NP benchmark statement.")
        raw = pdf.tobytes()

    broken_bytes = raw.replace(b"endstream", b"XXXXendstream", 1)
    parsed = run_parse_pdf(broken_bytes, "broken.pdf")
    assert parsed["pages"] == 1
    assert parsed["passages"]

    broken_path = tmp_path / "broken.pdf"
    broken_path.write_bytes(broken_bytes)
    rendered = run_render_page(broken_path, 1, scale=1.5)
    assert rendered.startswith(b"\x89PNG\r\n\x1a\n")
    assert run_detect_arxiv_id(broken_path) is None


def test_h3_phase3_encrypted_drive_backups_tamper_and_wrong_key(tmp_path):
    from backend.workspace.backup_crypto import ENCRYPTION_MAGIC, decrypt_file, encrypt_file
    from backend.workspace.backups import BackupManager, verify_archive

    plain = tmp_path / "sample.bin"
    plain.write_bytes(b"axiom-secret-backup-payload" * 64)
    enc = tmp_path / "sample.bin.enc"
    dec = tmp_path / "sample.dec.bin"
    good_key = "correct-horse-battery-staple"  # noqa: S105
    wrong_key = "wrong-horse-battery-staple"  # noqa: S105

    encrypt_file(plain, enc, good_key)
    ciphertext = enc.read_bytes()
    assert ciphertext.startswith(ENCRYPTION_MAGIC)
    assert b"axiom-secret-backup-payload" not in ciphertext

    decrypt_file(enc, dec, good_key)
    assert dec.read_bytes() == plain.read_bytes()

    with pytest.raises(ValueError, match="wrong key or tampered"):
        decrypt_file(enc, dec, wrong_key)

    tampered = tmp_path / "sample.tampered.enc"
    mutated = bytearray(ciphertext)
    mutated[-1] ^= 0x01
    tampered.write_bytes(bytes(mutated))
    with pytest.raises(ValueError, match="wrong key or tampered"):
        decrypt_file(tampered, dec, good_key)

    # Full BackupManager round-trip without mock Drive: status reports encryption enabled.
    ws_root = tmp_path / "ws"
    Store(ws_root)
    status = BackupManager(ws_root).status()
    assert status["encrypted"] is True
    assert status["key_source"] == "auto"
    assert callable(verify_archive)


def test_m3_phase3_lockfile_hash_pinning_and_require_hashes():
    spec = importlib.util.spec_from_file_location("axiom_sec_check", ROOT / "scripts/qa/security_check.py")
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    checker.verify_lockfile_hashes(ROOT / "requirements.lock", ROOT / "scripts/macos/releases.py")


def test_m4_phase3_launcher_checks_hardened_runtime_and_launchd_log_rotation(tmp_path):
    from backend.run import rotate_launchd_logs

    launcher_src = (ROOT / "scripts/macos/Launcher.m").read_text(encoding="utf-8")
    for required in ("lstat(", "S_ISREG(", "getuid()", "S_IWGRP | S_IWOTH"):
        assert required in launcher_src

    builder_src = (ROOT / "scripts/macos/build_launcher.py").read_text(encoding="utf-8")
    assert '"--options", "runtime"' in builder_src

    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(mode=0o700)
    stdout_log = logs_dir / "launchd.stdout.log"
    stderr_log = logs_dir / "launchd.stderr.log"
    stdout_log.write_bytes(b"A" * 2048)
    stderr_log.write_bytes(b"ok\n")
    os.chmod(stdout_log, 0o644)

    linked_log = logs_dir / "launchd.stdout.log.1"
    # Pre-populate a normal backup then rotate twice to check shifting .1 -> .2.
    rotated_first = rotate_launchd_logs(logs_dir, max_bytes=1024, backup_count=2)
    assert rotated_first == ["launchd.stdout.log"]
    assert stdout_log.stat().st_size == 0
    assert (stdout_log.stat().st_mode & 0o777) == 0o600
    assert linked_log.read_bytes() == b"A" * 2048
    assert (linked_log.stat().st_mode & 0o777) == 0o600

    stdout_log.write_bytes(b"B" * 2048)
    rotated_second = rotate_launchd_logs(logs_dir, max_bytes=1024, backup_count=2)
    assert rotated_second == ["launchd.stdout.log"]
    assert linked_log.read_bytes() == b"B" * 2048
    assert (logs_dir / "launchd.stdout.log.2").read_bytes() == b"A" * 2048

    # Symlinked active log is skipped without modifying target.
    target = tmp_path / "external.log"
    target.write_bytes(b"keep-me" * 400)
    stdout_log.unlink()
    stdout_log.symlink_to(target)
    assert rotate_launchd_logs(logs_dir, max_bytes=100, backup_count=2) == []
    assert target.read_bytes() == b"keep-me" * 400


def test_os1_os2_os3_governance_files_and_hardened_ci():
    import yaml

    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Axiom contributors" in license_text

    security_policy = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "127.0.0.1" in security_policy
    assert "security/advisories/new" in security_policy
    assert "0.0.0.0" in security_policy  # noqa: S104

    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "127.0.0.1" in readme_text
    assert "0.0.0.0" in readme_text  # noqa: S104
    assert "SECURITY.md" in readme_text

    codeowners = (ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8")
    for guarded in (
        "/backend/api/security.py",
        "/backend/core/auth.py",
        "/backend/core/secrets.py",
        "/backend/core/pdf_worker.py",
        "/backend/workspace/backup_crypto.py",
        "/scripts/macos/",
        "/requirements.lock",
        "/package-lock.json",
        "/.github/",
    ):
        assert guarded in codeowners

    dependabot = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = {entry["package-ecosystem"] for entry in dependabot["updates"]}
    assert {"pip", "npm", "github-actions"}.issubset(ecosystems)

    ci_raw = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "pull_request_target" not in ci_raw
    ci = yaml.safe_load(ci_raw)
    assert ci["permissions"] == {"contents": "read"}
    uses_refs = re.findall(r"uses:\s*([^\s#]+)", ci_raw)
    assert uses_refs
    for ref in uses_refs:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Unpinned Action reference: {ref}"
    assert "npm run security:check" in ci_raw


def test_os5_axenc1_cross_openssl_compatibility(tmp_path, monkeypatch):
    from backend.workspace import backup_crypto

    plain = tmp_path / "payload.bin"
    plain.write_bytes(b"Axiom cross-OS test payload 1234567890\n" * 64)
    key = "cross-os-test-passphrase-2026"

    # Cross-check fallback resolution when OPENSSL_BIN is overridden.
    assert Path(backup_crypto._resolve_openssl_bin()).is_file()

    homebrew_openssl = Path("/opt/homebrew/bin/openssl")
    system_openssl = Path("/usr/bin/openssl")
    if system_openssl.is_file() and homebrew_openssl.is_file():
        enc_libre = tmp_path / "libre.enc"
        dec_ossl3 = tmp_path / "ossl3.dec"
        enc_ossl3 = tmp_path / "ossl3.enc"
        dec_libre = tmp_path / "libre.dec"

        monkeypatch.setattr(backup_crypto, "OPENSSL_BIN", str(system_openssl))
        backup_crypto.encrypt_file(plain, enc_libre, key)
        monkeypatch.setattr(backup_crypto, "OPENSSL_BIN", str(homebrew_openssl))
        backup_crypto.decrypt_file(enc_libre, dec_ossl3, key)
        assert dec_ossl3.read_bytes() == plain.read_bytes()

        backup_crypto.encrypt_file(plain, enc_ossl3, key)
        monkeypatch.setattr(backup_crypto, "OPENSSL_BIN", str(system_openssl))
        backup_crypto.decrypt_file(enc_ossl3, dec_libre, key)
        assert dec_libre.read_bytes() == plain.read_bytes()


def test_os6_pdf_worker_seatbelt_profile(tmp_path):
    from backend.core.pdf_worker import build_seatbelt_profile

    target_pdf = tmp_path / "paper.pdf"
    target_pdf.write_bytes(b"%PDF-1.4\n")
    profile = build_seatbelt_profile([target_pdf])
    lines = profile.splitlines()

    assert "(deny network*)" in lines
    assert '(deny file-write* (subpath "/"))' in lines
    home_deny_idx = next(i for i, line in enumerate(lines) if line.startswith('(deny file-read* (subpath "'))
    proj_allow_idx = next(
        i
        for i, line in enumerate(lines)
        if line.startswith("(allow file-read* (subpath ") and str(ROOT) in line
    )
    env_deny_idx = next(
        i for i, line in enumerate(lines) if line.startswith("(deny file-read* (literal ") and ".env" in line
    )
    pdf_allow_idx = next(
        i
        for i, line in enumerate(lines)
        if line.startswith("(allow file-read* (literal ") and "paper.pdf" in line
    )
    assert home_deny_idx < proj_allow_idx < env_deny_idx < pdf_allow_idx
