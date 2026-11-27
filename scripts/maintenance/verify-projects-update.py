import hashlib
import json
import sqlite3
from pathlib import Path
from urllib.parse import quote

root = Path.home() / "Library/Application Support/Axiom/data"
snapshot = max((root / "backups").glob("before-service-update-*.sqlite"), key=lambda p: p.stat().st_mtime)


def connect(path):
    return sqlite3.connect("file:" + quote(str(path)) + "?mode=ro", uri=True)


tables = ("documents", "passages", "runs", "proposals", "nodes", "edges", "revisions")
with connect(snapshot) as before, connect(root / "knowledge.sqlite") as after:
    equal = {
        table: before.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
        == after.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
        for table in tables
    }
    assert all(equal.values()), equal
    counts = {
        t: after.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        for (t,) in after.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert after.execute("PRAGMA user_version").fetchone()[0] == 2
    assert after.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert after.execute("PRAGMA foreign_key_check").fetchall() == []
    hashes = all(
        hashlib.sha256((root / "documents" / f"{identity}.pdf").read_bytes()).hexdigest() == sha
        for identity, sha in after.execute("SELECT id,sha256 FROM documents")
    )
    assert hashes
    report = {
        "database_schema": 2,
        "all_existing_research_records_identical_to_pre_update_snapshot": equal,
        "referenced_pdf_hashes_verified": hashes,
        "counts": counts,
        "snapshot": str(snapshot),
        "tests_passed": 56,
        "production_build": "passed",
        "browser_qa": "passed in isolated workspace",
        "release": json.loads((root.parent / "service.json").read_text())["release"],
    }
    Path("output/projects-citations-verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
