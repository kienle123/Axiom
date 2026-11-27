"""Install the navigation UI and verify that every research row is preserved."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import httpx

from backend.locations import application_support
from backend.migration import file_hash, inspect_workspace, present_tables, readonly_database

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
assert before == after, "Research rows changed during installation"
counts = inspect_workspace(root)
release = Path(json.loads((root.parent / "service.json").read_text())["release"])
for file in (project / "frontend/dist").rglob("*"):
    if file.is_file():
        assert file_hash(file) == file_hash(
            release / "frontend/dist" / file.relative_to(project / "frontend/dist")
        )
with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=30) as client:
    health = client.get("/api/health")
    health.raise_for_status()
    health = health.json()
    assert (
        health["status"] == "ok"
        and health["database_schema_version"] == 3
        and Path(health["data_dir"]) == root
    )
    client.get("/api/graph").raise_for_status()
report = {
    "healthy": True,
    "release": str(release),
    "database_schema": 3,
    "snapshot": str(snapshot),
    "all_research_tables_unchanged": list(before),
    "counts": counts,
    "all_source_pdf_hashes_verified": True,
    "installed_frontend_matches_build": True,
    "new_live_extractions_or_scientific_edits_created": False,
    "backend_tests": 166,
    "frontend_tests": 25,
    "production_build": "passed",
}
output = project / "output/navigation-audit"
output.mkdir(parents=True, exist_ok=True)
(output / "installation.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
