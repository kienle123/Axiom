"""Tests for Axiom's local loopback-only MCP server and tools."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core.auth import AUTH_HEADER
from backend.core.store import Store, dump, now, uid
from backend.main import create_app
from backend.mcp import AxiomApiClient, AxiomMcpServer, ToolRegistry, validate_loopback_api_url

ROOT = Path(__file__).resolve().parents[1]


def _make_pdf_bytes() -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text(
            (40, 50),
            "Theorem 1. For all x in [0, 1], E[X] <= 1.\nLemma 2. Variance is non-negative.",
        )
        return pdf.tobytes()


def _call_tool(server: AxiomMcpServer, msg_id: int, name: str, arguments: dict | None = None) -> dict:
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": msg_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    assert response is not None
    return response["result"]


def _result_json(result: dict) -> dict:
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"])


def _seed_document_and_proposal(http: TestClient, data_dir: Path, auth_value: str) -> tuple[str, str, str]:
    headers = {AUTH_HEADER: auth_value}
    upload = http.post(
        "/api/documents",
        headers=headers,
        files={"file": ("sample.pdf", _make_pdf_bytes(), "application/pdf")},
    )
    assert upload.status_code == 201
    doc_id = upload.json()["id"]
    passages = http.get(f"/api/documents/{doc_id}/passages", headers=headers).json()
    assert passages
    passage_id = passages[0]["id"]
    quote = "Theorem 1. For all x in [0, 1], E[X] <= 1."

    run_id = uid()
    proposal_id = uid()
    payload = {
        "type": "theorem",
        "statement": "Expectation is bounded above by one.",
        "original_statement": quote,
        "domain": "probability",
        "concepts": ["expectation"],
        "assumptions": ["x in [0, 1]"],
        "conditions": "x in [0, 1]",
        "parameters": "x",
        "units": "dimensionless",
        "uncertainty": "none",
        "latex": r"E[X] \le 1",
        "interpretation": "author_assertion",
        "anchors": [{"passage_id": passage_id, "quote": quote}],
        "evaluations": {
            "extraction_fidelity": "unknown",
            "evidence_quality": "unknown",
            "scientific_validity": "unknown",
        },
        "notes": "",
    }
    store = Store(data_dir)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
            (run_id, doc_id, "offline", "complete", "{}", "{}", None, None, now()),
        )
        db.execute(
            "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?)",
            (proposal_id, doc_id, run_id, "node", dump(payload), "pending", 1, now()),
        )
    return doc_id, passage_id, proposal_id


def test_validate_loopback_api_url_accepts_loopback_and_rejects_remote():
    assert validate_loopback_api_url("http://127.0.0.1:8000/") == "http://127.0.0.1:8000"
    assert validate_loopback_api_url("http://localhost:8123") == "http://localhost:8123"
    assert validate_loopback_api_url("http://api.localhost:8000") == "http://api.localhost:8000"
    assert validate_loopback_api_url("http://[::1]:8000") == "http://[::1]:8000"

    bad_urls = [
        "",
        "https://127.0.0.1:8000",
        "http://192.168.1.25:8000",
        "http://example.com:8000",
        "http://127.0.0.1.evil.com:8000",
        "http://user:pass@127.0.0.1:8000",
        "http://127.0.0.1:8000?secret=1",
        "http://127.0.0.1:8000#frag",
    ]
    for bad in bad_urls:
        with pytest.raises(ValueError):
            validate_loopback_api_url(bad)


def test_api_client_disables_proxy_env_and_never_leaks_auth_value(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    sample_value = "axiom-sample-header-value-" + "123456"
    (data_dir / ".auth_token").write_text(sample_value + "\n", encoding="utf-8")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:9999")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:9999")

    client = AxiomApiClient(data_dir=data_dir)
    try:
        assert client._client.trust_env is False
        assert client._client.follow_redirects is False

        def failing_transport(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"detail": "Authentication required"})

        client._client = httpx.Client(
            base_url="http://127.0.0.1:8000",
            transport=httpx.MockTransport(failing_transport),
            trust_env=False,
        )
        with pytest.raises(Exception) as exc_info:
            client.health()
        assert sample_value not in str(exc_info.value)
        assert "401" in str(exc_info.value)
    finally:
        client.close()


def test_mcp_protocol_stdio_framing_and_readonly_mode(tmp_path):
    app = create_app(tmp_path / "data", allow_test_host=False, require_auth=True)
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_http:
        api = AxiomApiClient(data_dir=tmp_path / "data", http_client=test_http)
        ro_registry = ToolRegistry(api, readonly=True)
        ro_server = AxiomMcpServer(ro_registry)

        ro_names = [tool["name"] for tool in ro_registry.list_tools()]
        assert "axiom_get_node" in ro_names
        assert "axiom_update_node" not in ro_names
        assert "axiom_create_node" not in ro_names

        blocked = _call_tool(
            ro_server,
            1,
            "axiom_update_node",
            {"node_id": "abc", "expected_version": 1, "note": "should block", "statement": "new text"},
        )
        assert blocked["isError"] is True
        assert "read-only" in blocked["content"][0]["text"]

        stdin = io.StringIO(
            "\n".join(
                [
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "initialize",
                            "params": {"protocolVersion": "2025-03-26"},
                        }
                    ),
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
                    json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
                    "{not valid json",
                    json.dumps({"jsonrpc": "2.0", "id": 4, "method": "unknown/method"}),
                ]
            )
            + "\n"
        )
        stdout = io.StringIO()
        ro_server.serve_stdio(stdin=stdin, stdout=stdout)
        lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        assert [line.get("id") for line in lines] == [1, 2, 3, None, 4]
        assert lines[0]["result"]["protocolVersion"] == "2025-03-26"
        assert lines[1]["result"] == {}
        assert [t["name"] for t in lines[2]["result"]["tools"]] == ro_names
        assert lines[3]["error"]["code"] == -32700
        assert lines[4]["error"]["code"] == -32601


def test_mcp_end_to_end_node_proposal_edge_and_audit_flow(tmp_path):
    data_dir = tmp_path / "data"
    app = create_app(data_dir, allow_test_host=False, require_auth=True)
    auth_value = (data_dir / ".auth_token").read_text(encoding="utf-8").strip()

    with TestClient(app, base_url="http://127.0.0.1:8000") as test_http:
        doc_id, passage_id, proposal_id = _seed_document_and_proposal(test_http, data_dir, auth_value)
        api = AxiomApiClient(data_dir=data_dir, http_client=test_http)
        server = AxiomMcpServer(ToolRegistry(api, readonly=False))

        # 1. Read tools
        health = _result_json(_call_tool(server, 1, "axiom_health"))
        assert health["status"] == "ok"
        assert health["application"] == "axiom"

        docs = _result_json(_call_tool(server, 2, "axiom_list_documents"))
        assert docs["count"] == 1
        assert docs["documents"][0]["id"] == doc_id

        listed = _result_json(_call_tool(server, 3, "axiom_list_nodes", {"document_id": doc_id}))
        assert listed["total_matched"] == 1
        assert listed["nodes"][0]["id"] == proposal_id
        assert listed["nodes"][0]["review_status"] == "pending"

        passages = _result_json(
            _call_tool(server, 4, "axiom_get_passages", {"document_id": doc_id, "q": "Lemma 2"})
        )
        assert passages["total_matched"] == 1
        assert passages["passages"][0]["id"] == passage_id

        # 2. Review & accept proposal with partial edit preserving immutable anchors
        reviewed = _result_json(
            _call_tool(
                server,
                5,
                "axiom_review_proposal",
                {
                    "proposal_id": proposal_id,
                    "action": "accept",
                    "expected_version": 1,
                    "note": "Clarify boundedness statement",
                    "latex": r"\mathbb{E}[X] \le 1",
                },
            )
        )
        assert reviewed == {"id": proposal_id, "action": "accept"}

        fetched = _result_json(
            _call_tool(server, 6, "axiom_get_node", {"node_id": proposal_id, "include_history": True})
        )
        accepted_node = fetched["node"]
        assert accepted_node["review_status"] == "accepted"
        assert accepted_node["version"] == 2
        assert accepted_node["latex"] == r"\mathbb{E}[X] \le 1"
        assert accepted_node["original_statement"] == "Theorem 1. For all x in [0, 1], E[X] <= 1."
        assert accepted_node["anchors"][0]["passage_id"] == passage_id
        assert fetched["history"][-1]["note"] == "[MCP] Clarify boundedness statement"

        # 3. Attempted immutable provenance mutation is rejected cleanly
        immutable_err = _call_tool(
            server,
            7,
            "axiom_update_node",
            {
                "node_id": proposal_id,
                "expected_version": 2,
                "note": "Try changing quote",
                "original_statement": "rewritten quote",
            },
        )
        assert immutable_err["isError"] is True
        assert "Immutable" in immutable_err["content"][0]["text"]

        # 4. Partial knowledge + presentation edit updates node, presentation, and [MCP] ledger
        updated = _result_json(
            _call_tool(
                server,
                8,
                "axiom_update_node",
                {
                    "node_id": proposal_id,
                    "expected_version": 2,
                    "note": "Add domain note and display name",
                    "notes": "Holds for any [0, 1]-valued random variable.",
                    "name": "Unit-interval bound",
                },
            )
        )
        assert updated["version"] == 3
        assert updated["graph_version"] == 1

        # 5. Stale expected_version returns 409 conflict
        stale = _call_tool(
            server,
            9,
            "axiom_update_node",
            {
                "node_id": proposal_id,
                "expected_version": 2,
                "note": "Stale edit",
                "notes": "Should fail",
            },
        )
        assert stale["isError"] is True
        assert "409" in stale["content"][0]["text"]

        # 6. Presentation-only update works without touching Knowledge fields
        pres_only = _result_json(
            _call_tool(
                server,
                10,
                "axiom_update_node",
                {
                    "node_id": proposal_id,
                    "expected_version": 3,
                    "expected_graph_version": 1,
                    "note": "Collapse card",
                    "collapsed": True,
                },
            )
        )
        assert pres_only["graph_version"] == 2

        # 7. Manual node creation + edge create/update + delete/restore
        created = _result_json(
            _call_tool(
                server,
                11,
                "axiom_create_node",
                {
                    "document_id": doc_id,
                    "type": "lemma",
                    "statement": "Variance is always non-negative.",
                    "name": "Non-negative variance",
                },
            )
        )
        lemma_id = created["id"]

        edge_created = _result_json(
            _call_tool(
                server,
                12,
                "axiom_create_edge",
                {
                    "source": proposal_id,
                    "target": lemma_id,
                    "type": "supports",
                    "rationale": "Bounded random variables admit non-negative second moments.",
                },
            )
        )
        edge_id = edge_created["id"]

        edge_updated = _result_json(
            _call_tool(
                server,
                13,
                "axiom_update_edge",
                {
                    "edge_id": edge_id,
                    "expected_version": 1,
                    "expected_graph_version": 0,
                    "rationale": "Updated rationale linking Theorem 1 and Lemma 2.",
                },
            )
        )
        assert edge_updated["version"] == 2

        deleted = _result_json(
            _call_tool(
                server,
                14,
                "axiom_delete_or_restore_item",
                {
                    "kind": "edge",
                    "item_id": edge_id,
                    "action": "delete",
                    "expected_version": 2,
                    "expected_graph_version": 1,
                },
            )
        )
        assert deleted["deleted"] is True

        restored = _result_json(
            _call_tool(
                server,
                15,
                "axiom_delete_or_restore_item",
                {
                    "kind": "edge",
                    "item_id": edge_id,
                    "action": "restore",
                    "expected_version": 2,
                    "expected_graph_version": deleted["graph_version"],
                },
            )
        )
        assert restored["deleted"] is False


def test_mcp_cli_module_stdio_smoke(tmp_path):
    env = {
        **os.environ,
        "AXIOM_DATA_DIR": str(tmp_path / "data"),
        "PYTHONPATH": str(ROOT),
    }
    stdin_payload = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]
    )
    proc = subprocess.run(
        [sys.executable, "-m", "backend.mcp"],
        cwd=ROOT,
        env=env,
        input=stdin_payload + "\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert proc.stderr == ""
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["id"] == 1
    assert lines[1]["id"] == 2
    assert len(lines[1]["result"]["tools"]) == 11
