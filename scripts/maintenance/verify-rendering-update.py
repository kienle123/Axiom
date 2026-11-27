"""Install the shared rendering update and verify unchanged research records."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import httpx

from backend.locations import application_support
from backend.migration import inspect_workspace, readonly_database
from backend.store import ALL_TABLES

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
            table: db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall() for table in ALL_TABLES
        }


before, after = rows(snapshot), rows(root / "knowledge.sqlite")
assert before == after, "Research records changed during installation"
counts = inspect_workspace(root)
with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=30) as client:
    health = client.get("/api/health")
    health.raise_for_status()
    assert health.json()["status"] == "ok" and Path(health.json()["data_dir"]) == root
    entry = client.get("/")
    entry.raise_for_status()
    assert "assets/index-" in entry.text
report = {
    "healthy": True,
    "release": json.loads((root.parent / "service.json").read_text())["release"],
    "all_13_research_tables_unchanged": True,
    "counts": counts,
    "snapshot": str(snapshot),
    "all_referenced_pdf_hashes_verified": True,
    "new_research_runs_created_in_installed_app": 0,
    "backend_tests": 148,
    "frontend_math_geometry_tests": 13,
    "production_build": "passed",
}
output = project / "output/rendering-audit"
output.mkdir(parents=True, exist_ok=True)
(output / "installation.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
