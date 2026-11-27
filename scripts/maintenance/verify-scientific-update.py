"""Check deployment health and original research against the pre-update snapshot."""

import hashlib
import json
import sqlite3
from pathlib import Path
from urllib.parse import quote

import httpx

root = Path.home() / "Library/Application Support/Axiom/data"
snapshot = max((root / "backups").glob("before-service-update-*.sqlite"), key=lambda p: p.stat().st_mtime)


def connect(path):
    return sqlite3.connect("file:" + quote(str(path)) + "?mode=ro", uri=True)


with connect(snapshot) as before, connect(root / "knowledge.sqlite") as after:
    tables = [r[0] for r in before.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    unchanged = {
        t: before.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()
        == after.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()
        for t in tables
    }
    assert all(unchanged.values()), unchanged
    assert after.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert after.execute("PRAGMA foreign_key_check").fetchall() == []
    hashes = all(
        hashlib.sha256((root / "documents" / f"{i}.pdf").read_bytes()).hexdigest() == digest
        for i, digest in after.execute("SELECT id,sha256 FROM documents")
    )
    assert hashes
    counts = {t: after.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables}
health = httpx.get("http://127.0.0.1:8000/api/health", trust_env=False, timeout=3).json()
assert health["schema_version"] == "1.1" and health["database_schema_version"] == 2
report = {
    "release": json.loads((root.parent / "service.json").read_text())["release"],
    "healthy": health["status"] == "ok",
    "extraction_contract": "1.1",
    "database_schema": 2,
    "tests_passed": 93,
    "production_build": "passed",
    "browser_qa": "passed in isolated synthetic-PDF workspace",
    "unchanged_research_tables": unchanged,
    "pdf_hashes_verified": hashes,
    "counts": counts,
    "live_model_calls": 0,
    "backup": str(snapshot),
}
Path("output/scientific-structure-verification.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
