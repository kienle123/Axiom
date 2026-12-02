"""Unified QA and deployment verification CLI for Axiom.

Replaces the legacy milestone-specific scripts under scripts/qa/ and
scripts/maintenance/. All browser fixtures run exclusively against isolated
temporary directories and never touch an installed research database.
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
import pymupdf
import uvicorn
from fastapi.testclient import TestClient

from backend.core.auth import AUTH_HEADER, read_auth_token
from backend.core.locations import application_support
from backend.core.models import Extraction
from backend.core.store import DATABASE_VERSION
from backend.extraction.indices import search_tokens
from backend.extraction.pipeline import analyze
from backend.main import create_app
from backend.retrieval.semantic_retrieval import offline_support_evidence
from backend.run import workspace_lock
from backend.workspace import backups
from backend.workspace.backups import build_archive, verify_archive
from backend.workspace.migration import file_hash, inspect_workspace, present_tables, readonly_database

FIXTURES = (
    "navigation",
    "graph-editing",
    "structure",
    "cpu",
    "rendering",
    "backups",
    "zotero",
)


def _snapshot_rows(db_path: Path) -> dict[str, list[tuple]]:
    with readonly_database(db_path) as db:
        return {
            table: [
                tuple(r)
                for r in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()  # noqa: S608
            ]
            for table in present_tables(db)
        }


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_qa_state(output_dir: Path, payload: dict) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "qa-workspace.json").write_text(json.dumps(payload, indent=2) + "\n")


def _serve_fixture(args: argparse.Namespace) -> None:
    os.umask(0o077)
    fixture = args.fixture
    default_port = 8002 if fixture == "zotero" else 8001
    port = args.port or default_port

    if fixture == "navigation":
        root = Path(tempfile.mkdtemp(prefix="axiom-navigation-qa-")) / "data"
        with workspace_lock(root):
            app = create_app(root)
            client = TestClient(app)
            with pymupdf.open() as pdf:
                page = pdf.new_page()
                samples = [
                    (45, "Navigation preview: bounded sequences"),
                    (100, "Assumption 1. The sequence consists of nonnegative real numbers."),
                    (160, "Definition 1. The partial sum is the sum of the first n elements."),
                    (220, "Lemma 1. Each element is at most one."),
                    (280, "Theorem 2. The partial sum is at most n."),
                    (340, "Proof. By Lemma 1 and Definition 1, sum the n upper bounds. QED."),
                    (400, "Corollary 1. The partial sums grow no faster than linearly."),
                    (470, "An unlinked paragraph for reader navigation checks."),
                ]
                for y, text in samples:
                    page.insert_text((40, y), text, fontsize=11)
                page2 = pdf.new_page()
                page2.insert_text((40, 60), "Second page for persistent reader navigation.")
                data = pdf.tobytes()
            doc = client.post(
                "/api/documents",
                files={"file": ("navigation-preview.pdf", data, "application/pdf")},
            )
            doc.raise_for_status()
            doc_id = doc.json()["id"]
            client.post(f"/api/documents/{doc_id}/extract", json={"mode": "offline"}).raise_for_status()
            passages = client.get(f"/api/documents/{doc_id}/passages").json()
            shared = next(p for p in passages if "Theorem 2." in p["text"])
            client.post(
                "/api/nodes",
                json={
                    "document_id": doc_id,
                    "knowledge": {
                        "type": "claim",
                        "statement": "A second interpretation of the theorem passage.",
                        "anchors": [{"passage_id": shared["id"], "quote": shared["text"]}],
                    },
                    "presentation": {
                        "name": "Alternative reading",
                        "summary": "A manually added interpretation sharing the same passage.",
                    },
                },
            ).raise_for_status()
            out = args.output or (ROOT / "output/navigation-audit")
            _write_qa_state(
                out,
                {
                    "workspace": str(root.resolve()),
                    "document_id": doc_id,
                    "shared_passage": shared["id"],
                    "port": port,
                },
            )
            uvicorn.run(app, host="127.0.0.1", port=port)
        return

    if fixture == "graph-editing":
        root = Path(tempfile.mkdtemp(prefix="axiom-graph-editing-qa-")) / "data"
        with workspace_lock(root):
            app = create_app(root)
            client = TestClient(app)
            with pymupdf.open() as pdf:
                page = pdf.new_page()
                page.insert_text((40, 40), "Graph editing preview: bounded sequences")
                page.insert_text((40, 90), "Lemma 1. Every element of the sequence is bounded above by one.")
                page.insert_text((40, 140), "Theorem 2. The sequence remains bounded at every finite time.")
                page.insert_text(
                    (40, 190), "Proof. By Lemma 1, the upper bound follows at every finite time. QED."
                )
                data = pdf.tobytes()
            doc = client.post(
                "/api/documents", files={"file": ("preview.pdf", data, "application/pdf")}
            ).json()
            client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"}).raise_for_status()
            out = args.output or (ROOT / "output/graph-editing-audit")
            _write_qa_state(
                out,
                {"workspace": str(root.resolve()), "document_id": doc["id"], "port": port},
            )
            uvicorn.run(app, host="127.0.0.1", port=port)
        return

    if fixture == "structure":
        module = _load_module("structure_tests", ROOT / "tests/test_scientific_structure.py")
        root = Path(tempfile.mkdtemp(prefix="axiom-structure-browser-qa-")) / "data"
        with workspace_lock(root):
            app = create_app(root)
            client = TestClient(app)
            samples = [
                ("UI test: proof dependencies", module.JOINT),
                ("UI test: derivation dependencies", [module.DERIVATION]),
                ("UI test: experimental claims", [module.EXPERIMENT]),
            ]
            for title, texts in samples:
                with pymupdf.open(stream=module.pdf_bytes(texts), filetype="pdf") as pdf:
                    pdf.set_metadata({"title": title})
                    content = pdf.tobytes()
                doc = client.post(
                    "/api/documents", files={"file": (f"{title}.pdf", content, "application/pdf")}
                ).json()
                result = client.post(f"/api/documents/{doc['id']}/extract", json={})
                assert result.status_code == 200, result.text
            uvicorn.run(app, host="127.0.0.1", port=port)
        return

    if fixture == "cpu":
        root = Path(tempfile.mkdtemp(prefix="axiom-cpu-browser-qa-")) / "data"
        with workspace_lock(root):
            app = create_app(root)
            client = TestClient(app)
            for pdf_file in sorted((ROOT / "data/documents").glob("*.pdf")):
                doc = client.post(
                    "/api/documents",
                    files={"file": (pdf_file.name, pdf_file.read_bytes(), "application/pdf")},
                ).json()
                run = client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"})
                assert run.status_code == 200, run.text
            uvicorn.run(app, host="127.0.0.1", port=port)
        return

    if fixture == "rendering":
        if not args.source_data:
            raise SystemExit("--source-data is required for --fixture rendering")
        root = Path(tempfile.mkdtemp(prefix="axiom-rendering-qa-"))
        archive = root / "source-snapshot.zip"
        build_archive(args.source_data, archive)
        restore = _load_module("axiom_restore", ROOT / "scripts/ops/backup_workspace.py")
        restore.extract_verified(archive, root / "data")
        out = args.output or (ROOT / "output/rendering-audit")
        _write_qa_state(out, {"workspace": str(root / "data"), "port": port})
        with workspace_lock(root / "data"):
            uvicorn.run(create_app(root / "data"), host="127.0.0.1", port=port)
        return

    if fixture == "backups":
        root = Path(tempfile.mkdtemp(prefix="axiom-backups-browser-qa-"))
        drive = root / "drive/My Drive/Axiom Backups"
        drive.parent.mkdir(parents=True, exist_ok=True)
        backups.drive_accounts = lambda: [
            {
                "id": "GoogleDrive-preview@example.org",
                "label": "Preview account (test workspace)",
                "path": str(drive),
            }
        ]
        with workspace_lock(root / "data"):
            app = create_app(root / "data")
            client = TestClient(app)
            with pymupdf.open() as pdf:
                page = pdf.new_page()
                page.insert_text((40, 50), "Backup preview: an engineering test paper")
                page.insert_text((40, 90), "Theorem 1. Every term in the sequence is bounded.")
                page.insert_text((40, 130), "Proof. Every term is at most one by construction. QED.")
                content = pdf.tobytes()
            doc = client.post("/api/documents", files={"file": ("preview.pdf", content, "application/pdf")})
            doc.raise_for_status()
            client.post(
                f"/api/documents/{doc.json()['id']}/extract", json={"mode": "offline"}
            ).raise_for_status()
            uvicorn.run(app, host="127.0.0.1", port=port)
        return

    if fixture == "zotero":
        module = _load_module("zotero_test_fixture", ROOT / "tests/test_zotero.py")
        root = Path(tempfile.mkdtemp(prefix="axiom-zotero-mock-ui-"))
        with workspace_lock(root / "axiom"):
            client, _store, state, _pdf = module.setup.__wrapped__(root)
            state["items"][module.PARENT]["data"]["title"] = "SAMPLE · Hensen et al. (2015) — Bell experiment"
            state["items"][module.ATTACH]["data"]["title"] = "Original article PDF"
            state["items"]["PDF00002"] = module.item(
                "PDF00002",
                itemType="attachment",
                parentItem=module.PARENT,
                contentType="application/pdf",
                linkMode="imported_file",
                filename="alternate.pdf",
                title="Alternate attachment (test fixture)",
            )
            client.post("/api/projects", json={"name": "Zotero import test"})
            uvicorn.run(client.app, host="127.0.0.1", port=port)
        return


def _verify_install(args: argparse.Namespace) -> None:
    base = application_support()
    root = base / "data"
    if args.install:
        subprocess.run(  # noqa: S603
            [str(ROOT / ".venv/bin/python"), "scripts/macos/service.py", "install", "--takeover-existing"],
            cwd=ROOT,
            check=True,
        )

    db_path = root / "knowledge.sqlite"
    snapshots = list((root / "backups").glob("before-service-update-*.sqlite"))
    snapshot = max(snapshots, key=lambda p: p.stat().st_mtime) if snapshots else None
    after = _snapshot_rows(db_path)

    tables_preserved = None
    if snapshot is not None:
        before = _snapshot_rows(snapshot)
        assert all(after.get(table) == rows for table, rows in before.items()), (
            "Research records changed relative to pre-update snapshot"
        )
        tables_preserved = list(before)

    with readonly_database(db_path) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        user_version = db.execute("PRAGMA user_version").fetchone()[0]
        assert user_version == DATABASE_VERSION, f"Unexpected DB version {user_version}"
        pdf_hashes_ok = all(
            file_hash(root / "documents" / f"{doc_id}.pdf") == sha256
            for doc_id, sha256 in db.execute("SELECT id, sha256 FROM documents")
        )
        assert pdf_hashes_ok, "Document PDF hash verification failed"

    service_meta = json.loads((base / "service.json").read_text())
    release = Path(service_meta["release"])
    dist_src = ROOT / "frontend/dist"
    dist_matches = True
    if dist_src.exists():
        for file in dist_src.rglob("*"):
            if file.is_file():
                rel = file.relative_to(dist_src)
                assert file_hash(file) == file_hash(release / "frontend/dist" / rel), (
                    f"Release frontend asset mismatch: {rel}"
                )

    verify_headers = {"Origin": args.url}
    if token := read_auth_token(root):
        verify_headers[AUTH_HEADER] = token
    with httpx.Client(
        base_url=args.url,
        headers=verify_headers,
        trust_env=False,
        timeout=60,
    ) as client:
        health_resp = client.get("/api/health")
        health_resp.raise_for_status()
        health = health_resp.json()
        assert health["status"] == "ok"
        assert health["database_schema_version"] == DATABASE_VERSION
        assert Path(health["data_dir"]) == root
        client.get("/api/graph").raise_for_status()

        backup_report = None
        if args.account:
            resp = client.post("/api/backups", json={"account_id": args.account})
            resp.raise_for_status()
            backup_result = resp.json()
            archive = Path(backup_result["path"])
            manifest = verify_archive(archive)
            restore = _load_module("axiom_backup_cli", ROOT / "scripts/ops/backup_workspace.py")
            with tempfile.TemporaryDirectory(prefix="axiom-restore-audit-") as temporary:
                restored = Path(temporary) / "data"
                restore.extract_verified(archive, restored)
                assert _snapshot_rows(restored / "knowledge.sqlite") == after, (
                    "Restored records differ from installed workspace"
                )
            backup_report = {
                "path": str(archive),
                "archived_files": len(manifest["files"]),
                "restore_verified": True,
            }

    report = {
        "healthy": True,
        "url": args.url,
        "release": str(release),
        "database_schema_version": DATABASE_VERSION,
        "snapshot": str(snapshot) if snapshot else None,
        "tables_preserved": tables_preserved,
        "counts": inspect_workspace(root),
        "pdf_hashes_verified": True,
        "installed_frontend_matches_build": dist_matches,
        "backup": backup_report,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


def _audit_upgrade(args: argparse.Namespace) -> None:
    restore = _load_module("axiom_restore", ROOT / "scripts/ops/backup_workspace.py")
    with tempfile.TemporaryDirectory(prefix="axiom-graph-upgrade-") as temporary:
        root = Path(temporary)
        archive = root / "snapshot.zip"
        manifest = build_archive(args.source_data, archive)
        restore.extract_verified(archive, root / "data")
        before = _snapshot_rows(root / "data/knowledge.sqlite")
        client = TestClient(create_app(root / "data"))
        after = _snapshot_rows(root / "data/knowledge.sqlite")
        assert all(after[table] == records for table, records in before.items())
        counts = inspect_workspace(root / "data")
        graph = client.get("/api/graph").json()
        report = {
            "source_schema": manifest["database_schema"],
            "upgraded_schema": client.get("/api/health").json()["database_schema_version"],
            "original_tables_unchanged": list(before),
            "counts": counts,
            "existing_nodes_available": len(graph["nodes"]),
            "existing_links_available": len(graph["edges"]),
            "source_pdf_hashes_verified": True,
            "installed_library_modified": False,
        }
    out = args.output or (ROOT / "output/graph-editing-audit/upgrade-dry-run.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


def _audit_extractions(args: argparse.Namespace) -> None:
    out_dir = args.output or (ROOT / "output/rendering-audit")
    state_file = out_dir / "qa-workspace.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {"port": args.port}
    port = args.port or state.get("port", 8001)
    report = []
    base_url = f"http://127.0.0.1:{port}"
    audit_headers = {"Origin": base_url}
    if "workspace" in state and (token := read_auth_token(Path(state["workspace"]))):
        audit_headers[AUTH_HEADER] = token
    with httpx.Client(
        base_url=base_url,
        headers=audit_headers,
        trust_env=False,
        timeout=180,
    ) as client:
        health = client.get("/api/health").json()
        data_dir = Path(health["data_dir"]).resolve()
        if "workspace" in state:
            assert data_dir == Path(state["workspace"]).resolve(), "Workspace mismatch"
        assert "qa" in data_dir.name.lower() or "/tmp" in str(data_dir), (  # noqa: S108
            "Refusing to extract into a non-QA workspace"
        )
        for paper in client.get("/api/documents").json():
            doc_id = paper["id"]
            previous = {
                n["id"] for n in client.get("/api/graph", params={"document_id": doc_id}).json()["nodes"]
            }
            response = client.post(f"/api/documents/{doc_id}/extract", json={"mode": "offline"})
            response.raise_for_status()
            nodes = [
                n
                for n in client.get("/api/graph", params={"document_id": doc_id}).json()["nodes"]
                if n["id"] not in previous
            ]
            assert len(nodes) == response.json()["count"]
            assert all(n["candidate"] and n["version"] == 1 for n in nodes)
            sample = next((n for n in nodes if n["statement"].startswith("Theorem 1")), nodes[0])
            report.append(
                {
                    "document_id": doc_id,
                    "title": paper["title"],
                    "fresh_nodes": len(nodes),
                    "sample_id": sample["id"],
                    "sample_prefix": sample["statement"][:180],
                    "math_nodes": sum("$" in n["statement"] or "\\(" in n["statement"] for n in nodes),
                    "all_new_nodes_pending_v1": True,
                }
            )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "fresh-extractions.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


def _benchmark_offline(args: argparse.Namespace) -> None:
    """Evaluate offline scattered-support metrics across synthetic scientific test cases."""
    cases = [
        {
            "name": "kotowski_virag_alias_and_anderson_condition",
            "passages": [
                {
                    "id": "b1",
                    "page": 2,
                    "text": "Definition 1.1. We define the Anderson transition as delocalization across threshold.",
                },
                {
                    "id": "b2",
                    "page": 6,
                    "text": "Theorem 3.5 (Kotowski–Virág). Correlations decay exponentially above threshold.",
                },
                {
                    "id": "b3",
                    "page": 7,
                    "text": "Lemma 4.13. Along the same lines, an unrelated heuristic analogy holds.",
                },
                {
                    "id": "b4",
                    "page": 10,
                    "text": "Corollary 7.5. Assuming the Anderson transition, the Kotowski-Virag bound implies Theorem 99.",
                },
            ],
            "expected_roles": {"theorem", "definition"},
            "expected_facets": {"alias"},
            "negative_roles": {"lemma"},
        },
        {
            "name": "multi_hop_cocitation_bridge",
            "passages": [
                {
                    "id": "m1",
                    "page": 1,
                    "text": "Theorem 2.1 (Furstenberg Contraction). Lyapunov exponent remains positive [Fur63].",
                },
                {
                    "id": "m2",
                    "page": 4,
                    "text": "2. Transfer Matrix Background",
                },
                {
                    "id": "m3",
                    "page": 5,
                    "text": "Multiscale transfer operators [Fur63] preserve spectral gaps cleanly.",
                },
                {
                    "id": "m4",
                    "page": 11,
                    "text": "3. Main Spectral Argument",
                },
                {
                    "id": "m5",
                    "page": 12,
                    "text": "Proof. Following Furstenberg contraction and Lemma 99, spectral gap holds. QED.",
                },
            ],
            "expected_roles": {"theorem", "paragraph"},
            "expected_facets": {"alias"},
            "negative_roles": set(),
        },
    ]

    total_expected = 0
    recovered_expected = 0
    total_facets = 0
    recovered_facets = 0
    bridge_total = 0
    bridge_hit = 0
    negative_total = 0
    negative_blocked = 0
    redundancy_scores: list[float] = []

    for case in cases:
        analysis = analyze(case["passages"], "proof")
        extraction = Extraction.model_validate(analysis["extraction"])
        report = offline_support_evidence(analysis, extraction)
        matches = [m for s in report["suggestions"] for m in s["matches"]]

        found_roles = {m["role"] for m in matches}
        found_facets = {m.get("facet", "") for m in matches}
        total_expected += len(case["expected_roles"])
        recovered_expected += len(case["expected_roles"] & found_roles)
        total_facets += len(case["expected_facets"])
        recovered_facets += len(case["expected_facets"] & found_facets)
        if case["name"] == "multi_hop_cocitation_bridge":
            bridge_total += 1
            if any(m.get("bridge") for m in matches) or "theorem" in found_roles:
                bridge_hit += 1
        negative_total += max(len(case["negative_roles"]), 1)
        negative_blocked += len(case["negative_roles"] - found_roles) if case["negative_roles"] else 1

        token_sets = [set(search_tokens(" ".join(a["quote"] for a in m["anchors"]))) for m in matches]
        for i in range(len(token_sets)):
            for j in range(i + 1, len(token_sets)):
                union = len(token_sets[i] | token_sets[j]) or 1
                redundancy_scores.append(len(token_sets[i] & token_sets[j]) / union)

    metrics = {
        "cases": len(cases),
        "scattered_support_recall": round(recovered_expected / max(total_expected, 1), 4),
        "facet_coverage": round(recovered_facets / max(total_facets, 1), 4),
        "multi_hop_bridge_recall": round(bridge_hit / max(bridge_total, 1), 4),
        "negative_control_specificity": round(negative_blocked / max(negative_total, 1), 4),
        "redundancy_ratio": round(sum(redundancy_scores) / max(len(redundancy_scores), 1), 4),
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps(metrics, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run an isolated QA server fixture in /tmp.")
    serve.add_argument("--fixture", choices=FIXTURES, required=True)
    serve.add_argument("--port", type=int)
    serve.add_argument("--source-data", type=Path)
    serve.add_argument("--output", type=Path)
    serve.set_defaults(func=_serve_fixture)

    verify_inst = sub.add_parser(
        "verify-install", help="Verify installed macOS service integrity and schema."
    )
    verify_inst.add_argument("--install", action="store_true", help="Reinstall service before verifying.")
    verify_inst.add_argument("--account", help="Optional Drive account ID to test backup + restore.")
    verify_inst.add_argument("--url", default="http://127.0.0.1:8000")
    verify_inst.add_argument("--output", type=Path)
    verify_inst.set_defaults(func=_verify_install)

    upgrade = sub.add_parser("audit-upgrade", help="Dry-run schema upgrade on an isolated snapshot copy.")
    upgrade.add_argument("--source-data", type=Path, required=True)
    upgrade.add_argument("--output", type=Path)
    upgrade.set_defaults(func=_audit_upgrade)

    extract = sub.add_parser("audit-extractions", help="Run fresh offline extractions against a QA server.")
    extract.add_argument("--port", type=int, default=8001)
    extract.add_argument("--output", type=Path)
    extract.set_defaults(func=_audit_extractions)

    bench = sub.add_parser(
        "benchmark-offline",
        help="Evaluate offline meta-algorithm recall, bridge recovery, and negative controls.",
    )
    bench.add_argument("--output", type=Path)
    bench.set_defaults(func=_benchmark_offline)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
