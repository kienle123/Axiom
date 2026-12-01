"""Automated Phase 1 cybersecurity regression tests."""

import hashlib
import importlib.util
import json
import os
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

    for doc in ("PROJECT/DECISIONS.md", "PROJECT/ISSUES.md"):
        assert "file:///Users/" not in (ROOT / doc).read_text(encoding="utf-8")
    assert "file:///Users/<user>/" not in (ROOT / "PROJECT/SECURITY.md").read_text(encoding="utf-8")
