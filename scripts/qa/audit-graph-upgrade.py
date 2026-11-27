"""Dry-run schema upgrade against a verified copy of an existing library."""

import argparse
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fastapi.testclient import TestClient

from backend.backups import build_archive
from backend.main import create_app
from backend.migration import inspect_workspace, present_tables, readonly_database


def rows(path):
    with readonly_database(path) as db:
        return {
            table: db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
            for table in present_tables(db)
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-data", type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "restore_for_graph_upgrade", project / "scripts/backup_workspace.py"
    )
    restore = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(restore)
    with tempfile.TemporaryDirectory(prefix="axiom-graph-upgrade-") as temporary:
        root = Path(temporary)
        archive = root / "snapshot.zip"
        manifest = build_archive(args.source_data, archive)
        restore.extract_verified(archive, root / "data")
        before = rows(root / "data/knowledge.sqlite")
        client = TestClient(create_app(root / "data"))
        after = rows(root / "data/knowledge.sqlite")
        assert all(after[table] == records for table, records in before.items())
        assert not after["graph_customizations"]
        counts = inspect_workspace(root / "data")
        graph = client.get("/api/graph").json()
        assert all(n["graph_version"] == 0 and not n["collapsed"] for n in graph["nodes"])
        report = {
            "source_schema": manifest["database_schema"],
            "upgraded_schema": client.get("/api/health").json()["database_schema_version"],
            "original_tables_unchanged": list(before),
            "new_graph_customizations_empty": True,
            "counts": counts,
            "existing_nodes_available": len(graph["nodes"]),
            "existing_links_available": len(graph["edges"]),
            "source_pdf_hashes_verified": True,
            "installed_library_modified": False,
        }
    output = project / "output/graph-editing-audit"
    output.mkdir(parents=True, exist_ok=True)
    (output / "upgrade-dry-run.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
