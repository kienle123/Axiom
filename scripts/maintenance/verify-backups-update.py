"""Install an update, create a Drive backup, and verify a separate restored copy.

Usage: .venv/bin/python scripts/maintenance/verify-backups-update.py
       --account GoogleDrive-YOUR_ACCOUNT --install
Writes a real backup to the explicitly selected Drive desktop account. It never
replaces the working library or removes existing backups.
"""

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

project = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project))
import httpx

from backend.backups import verify_archive
from backend.locations import application_support
from backend.migration import readonly_database
from backend.store import ALL_TABLES


def tables(root):
    with readonly_database(root / "knowledge.sqlite") as db:
        return {
            table: [tuple(r) for r in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
            for table in ALL_TABLES
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--output", type=Path, default=project / "output/backups-audit")
    args = parser.parse_args()
    base = application_support()
    root = base / "data"
    if args.install:
        subprocess.run(
            [str(project / ".venv/bin/python"), "scripts/macos_service.py", "install", "--takeover-existing"],
            cwd=project,
            check=True,
        )
        snapshot = max(
            (root / "backups").glob("before-service-update-*.sqlite"), key=lambda p: p.stat().st_mtime
        )
        with readonly_database(snapshot) as db:
            expected = {
                table: [tuple(r) for r in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
                for table in ALL_TABLES
            }
        assert expected == tables(root), "Installation changed research records"
    before = tables(root)
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=600) as client:
        health = client.get("/api/health")
        health.raise_for_status()
        assert Path(health.json()["data_dir"]) == root
        response = client.post("/api/backups", json={"account_id": args.account})
        response.raise_for_status()
        result = response.json()
    archive = Path(result["path"])
    manifest = verify_archive(archive)
    spec = importlib.util.spec_from_file_location("axiom_backup_cli", project / "scripts/backup_workspace.py")
    restore = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(restore)
    with tempfile.TemporaryDirectory(prefix="axiom-restore-audit-") as temporary:
        restored = Path(temporary) / "data"
        restore.extract_verified(archive, restored)
        assert tables(restored) == before, "Restored graph records differ from the captured workspace"
    assert tables(root) == before, "Backup verification changed research records"
    report = {
        "healthy": True,
        "release": json.loads((base / "service.json").read_text())["release"],
        "backup": result,
        "all_13_research_tables_unchanged": True,
        "separate_restore_matches_all_research_records": True,
        "archived_files": len(manifest["files"]),
        "cloud_upload_confirmed": False,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
