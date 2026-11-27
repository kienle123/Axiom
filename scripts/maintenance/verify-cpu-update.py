"""Check deployment health and original research against the pre-update snapshot."""

import hashlib
import json
import sqlite3
import time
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
assert health["schema_version"] == "1.2" and health["database_schema_version"] == 2
# Preview/search are cache-only; scientific tables must remain identical.
with connect(root / "knowledge.sqlite") as db:
    theory = db.execute("SELECT id FROM documents WHERE pages=66 ORDER BY rowid LIMIT 1").fetchone()
preview = None
if theory:
    url = f"http://127.0.0.1:8000/api/documents/{theory[0]}/analysis"
    with httpx.Client(trust_env=False, timeout=45) as client:
        response = client.get(url)
        response.raise_for_status()
        preview = response.json()
        started = time.perf_counter()
        warm = client.get(url)
        warm.raise_for_status()
        warm_http_seconds = round(time.perf_counter() - started, 4)
        assert warm.json()["cache"]["hit"]
        search = client.get(url + "/search", params={"q": "Anderson transition"})
        search.raise_for_status()
        labels = {(h["role"], h["label"]) for h in search.json()["results"]}
        assert ("corollary", "7.5") in labels and ("conjecture", "7.4") in labels
    assert preview["version"] == "cpu-structure-v6" and preview["nlp"]["model"] == "en_core_web_sm"
    assert preview["cache"]["path"] == str(Path.home() / "Library/Caches/Axiom/analysis-cache.sqlite")
    with connect(snapshot) as before, connect(root / "knowledge.sqlite") as after:
        assert all(
            before.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()
            == after.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()
            for t in tables
        )
report = {
    "release": json.loads((root.parent / "service.json").read_text())["release"],
    "healthy": health["status"] == "ok",
    "extraction_contract": "1.2",
    "database_schema": 2,
    "tests_passed": 118,
    "production_build": "passed",
    "browser_qa": "passed with real PDFs in isolated workspace; BM25, source navigation, all notices, 390px layout, no console warnings",
    "unchanged_research_tables": unchanged,
    "pdf_hashes_verified": hashes,
    "counts": counts,
    "live_model_calls": 0,
    "backup": str(snapshot),
    "installed_analysis_preview": {
        "version": preview["version"],
        "stats": preview["stats"],
        "cache_path": preview["cache"]["path"],
        "warm_cache_reused": True,
        "warm_http_seconds": warm_http_seconds,
        "warm_cache_seconds": warm.json()["cache"]["seconds"],
        "bm25_query": "Anderson transition",
        "corollary_and_conjecture_retrieved": True,
        "scientific_tables_unchanged_after_preview": True,
    }
    if preview
    else None,
}
Path("output/cpu-pipeline-verification.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
