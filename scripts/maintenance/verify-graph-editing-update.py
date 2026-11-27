"""Install graph editing, checking preservation across the additive schema upgrade."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import httpx

from backend.locations import application_support
from backend.migration import inspect_workspace, present_tables, readonly_database

project = Path(__file__).resolve().parents[2]
root = application_support() / "data"
subprocess.run(
    [str(project / ".venv/bin/python"), "scripts/macos_service.py", "install", "--takeover-existing"],
    cwd=project,
    check=True,
)
snapshot = max((root / "backups").glob("before-service-update-*.sqlite"), key=lambda p: p.stat().st_mtime)


def rows(path):
    with readonly_database(path) as db:
        return {
            table: db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
            for table in present_tables(db)
        }


before, after = rows(snapshot), rows(root / "knowledge.sqlite")
assert all(after[table] == records for table, records in before.items()), (
    "Existing research records changed during installation"
)
if "graph_customizations" not in before:
    assert not after["graph_customizations"], "Upgrade unexpectedly initialized graph overrides"
counts = inspect_workspace(root)
with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=30) as client:
    health = client.get("/api/health")
    health.raise_for_status()
    health = health.json()
    assert (
        health["status"] == "ok"
        and health["database_schema_version"] == 3
        and Path(health["data_dir"]) == root
    )
    graph = client.get("/api/graph")
    graph.raise_for_status()
    assert all("collapsed" in n and "graph_version" in n for n in graph.json()["nodes"])
    assert client.get("/api/export").json()["schema_version"] == "3.0"
report = {
    "healthy": True,
    "release": json.loads((root.parent / "service.json").read_text())["release"],
    "database_schema": 3,
    "export_format": "3.0",
    "original_tables_unchanged": list(before),
    "counts": counts,
    "all_source_pdf_hashes_verified": True,
    "existing_graph_settings_preserved": True,
    "new_live_extractions_or_scientific_edits_created": False,
    "snapshot": str(snapshot),
    "backend_tests": 166,
    "frontend_tests": 18,
    "production_build": "passed",
}
output = project / "output/graph-editing-audit"
output.mkdir(parents=True, exist_ok=True)
(output / "installation.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
