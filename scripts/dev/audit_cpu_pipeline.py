"""Reproducible local source/graph audit; never creates scientific proposals.

Usage: .venv/bin/python scripts/dev/audit_cpu_pipeline.py --data-dir data
The selected local PDFs and canonical database are read-only. Output includes
source excerpts and should be kept private with the research corpus.
"""

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.extraction.pipeline import analyze, fingerprint
from backend.retrieval.cache import AnalysisCache


def audit(data_dir, output):
    output.mkdir(parents=True, exist_ok=True)

    def connect():
        db = sqlite3.connect(
            "file:" + quote(str((data_dir / "knowledge.sqlite").resolve())) + "?mode=ro", uri=True
        )
        db.row_factory = sqlite3.Row
        return db

    def snapshot(db):
        tables = [
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return {
            t: hashlib.sha256(
                json.dumps(
                    [tuple(r) for r in db.execute(f'SELECT * FROM "{t}" ORDER BY rowid')],  # noqa: S608
                    ensure_ascii=False,
                ).encode()
            ).hexdigest()
            for t in tables
        }

    with connect() as db:
        before = snapshot(db)
        documents = [dict(d) for d in db.execute("SELECT id,title,pages FROM documents ORDER BY pages")]
    reports = []
    for doc in documents:
        with connect() as db:
            passages = [
                dict(p)
                for p in db.execute(
                    "SELECT id,page,text FROM passages WHERE document_id=? ORDER BY page,rowid", (doc["id"],)
                )
            ]
        pdf = data_dir / "documents" / f"{doc['id']}.pdf"
        key = fingerprint(passages, "auto")
        # Separate per-paper caches make the disk measurements attributable.
        cache = AnalysisCache(output / f"{doc['id']}-cache.sqlite")
        started = time.perf_counter()
        result, cold = cache.get_or_build(key, lambda: analyze(passages))
        elapsed = time.perf_counter() - started
        _, warm = cache.get_or_build(key, lambda: analyze(passages))
        units = result["units"]

        def name(n):
            matches = [
                u
                for u in units
                if u["text"].startswith(n["statement"])
                and u["role"]
                == (
                    {
                        "concept": "definition",
                        "hypothesis": "conjecture",
                        "mathematical_relation": "equation",
                    }.get(n["type"], n["type"])
                )
            ]
            if matches:
                u = matches[0]
                return (
                    f"Proof of {u['goal_kind']} {u['goal']}"
                    if u["role"] == "proof" and u["goal"]
                    else f"{u['role'].capitalize()} {u['label']}".strip()
                )
            return n["type"] + ": " + n["statement"][:100]

        names = {n["key"]: name(n) for n in result["extraction"]["nodes"]}
        edges = [
            {
                "source": names[e["source_key"]],
                "relation": e["type"],
                "target": names[e["target_key"]],
                "anchors": e["anchors"],
            }
            for e in result["extraction"]["edges"]
        ]
        retrieval = {
            q: [
                {"role": r["role"], "label": r["label"], "page": r["page"], "text": r["text"][:250]}
                for r in cache.search(key, q, 5)
            ]
            for q in ("Anderson transition", "Furstenberg theorem", "spectral gap", "245 trials Bell")
        }
        metadata = {
            **doc,
            "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
            "pdf_bytes": pdf.stat().st_size,
            "source_text_bytes": sum(len(p["text"].encode()) for p in passages),
            "version": result["version"],
            "nlp": result["nlp"],
            "stats": result["stats"],
            "wall_seconds": round(elapsed, 4),
            "initial_cache": cold,
            "warm_cache": warm,
            "cache_file_bytes": cache.path.stat().st_size,
            "graph_json_bytes": len(json.dumps(result["extraction"], ensure_ascii=False).encode()),
            "analysis_json_bytes": len(json.dumps(result, ensure_ascii=False).encode()),
            "named_edges": edges,
            "retrieval": retrieval,
        }
        (output / f"{doc['id']}-analysis.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        )
        reports.append(metadata)
        print(
            json.dumps(
                {
                    k: metadata[k]
                    for k in (
                        "title",
                        "pages",
                        "version",
                        "stats",
                        "wall_seconds",
                        "cache_file_bytes",
                        "graph_json_bytes",
                    )
                },
                ensure_ascii=False,
            )
        )
    with connect() as db:
        after = snapshot(db)
    if before != after:
        raise RuntimeError("Canonical scientific data changed during the read-only audit")
    report = {
        "canonical_tables_unchanged": before == after,
        "canonical_table_digests": before,
        "documents": reports,
        "evaluation_scope": "Exploratory development audit of two local PDFs plus synthetic regression tests; no blind held-out precision/recall benchmark.",
    }
    (output / "measurements.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    annotate(report, output)
    return report


def annotate(report, output):
    fixture = Path(__file__).resolve().parents[2] / "examples/cpu-audit-cases.json"
    if not fixture.exists():
        return
    annotation = json.loads(fixture.read_text())
    document = next((d for d in report["documents"] if d["pdf_sha256"] == annotation["pdf_sha256"]), None)
    if not document:
        return
    for case in annotation["cases"]:
        found = any(
            all(case[k] == "*" or case[k] == edge[k] for k in ("source", "relation", "target"))
            for edge in document["named_edges"]
        )
        case["observed"] = "present" if found else "absent"
        case["status"] = (
            "known_gap"
            if case["expected"] == "known_missing" and not found
            else "pass"
            if case["expected"] == case["observed"]
            else "changed"
        )
    (output / "manual-case-results.json").write_text(
        json.dumps(annotation, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("output/cpu-pipeline-audit"))
    args = parser.parse_args()
    audit(args.data_dir, args.output)
