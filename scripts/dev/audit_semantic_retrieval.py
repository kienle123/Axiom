"""Compare BM25 and MiniLM on the existing source-anchored CPU audit cases.

Run each mode in a separate process, using a common disposable --work-dir.
Run prepare first, keyword for the baseline, then semantic twice for cold/warm
vectors. Use extraction with a separate empty work directory to time the full
pipeline. No mode makes network requests or writes to the research workspace.
"""

import argparse
import json
import platform
import resource
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.core.models import Extraction
from backend.extraction.pipeline import analyze, fingerprint
from backend.extraction.providers import OfflineProvider
from backend.retrieval.cache import AnalysisCache
from backend.retrieval.semantic_model import Encoder
from backend.retrieval.semantic_retrieval import MIN_SIMILARITY, Corpus, Query, review_queries

# Passage text chosen from the manually annotated development cases.
CUES = {
    ("Proof of lemma 3.4", "Lemma 3.3"): (19, "Recognizing from the previous lemma"),
    ("Proof of lemma 3.4", "Lemma 2.22"): (19, "utilizing the result from Lemma 2.22"),
    ("Proof of lemma 3.8", "Theorem 3.5"): (21, "the result of the Kotowski-"),
    ("Proof of theorem 7.2", "Theorem 7.3"): (60, "The proof of the theorem above requires"),
    ("Corollary 7.5", "Conjecture 7.4"): (61, "Corollary 7.5. Assuming the Anderson transition"),
}


def paper_data(data_dir, annotations):
    # Use the checkpointed database as a read-only audit input.
    uri = (data_dir / "knowledge.sqlite").resolve().as_uri()
    with closing(sqlite3.connect(uri + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        document = db.execute(
            "SELECT id,pages FROM documents WHERE sha256=?", (annotations["pdf_sha256"],)
        ).fetchone()
        if document is None:
            raise ValueError("The annotated PDF is absent from the selected database snapshot.")
        passages = [
            dict(row)
            for row in db.execute(
                "SELECT id,page,text FROM passages WHERE document_id=? ORDER BY page,rowid", (document["id"],)
            )
        ]
    return document, passages


def audit_queries(cases, analysis, passages):
    units = {unit["id"]: unit for unit in analysis["units"]}
    units_by_node = {key: units[unit] for key, unit in analysis["node_units"].items()}

    def name(unit):
        if unit["role"] == "proof" and unit["goal"]:
            return f"Proof of {unit['goal_kind']} {unit['goal']}"
        return f"{unit['role'].capitalize()} {unit['label']}".strip()

    present = {}
    for edge in analysis["extraction"]["edges"]:
        source = name(units_by_node[edge["source_key"]])
        target = name(units_by_node[edge["target_key"]])
        present.setdefault((source, edge["type"], target), edge)
    by_passage = {passage["id"]: passage for passage in passages}
    queries = []
    negatives = []
    for case in cases:
        source, relation, target = (case[key] for key in ("source", "relation", "target"))
        key = (source, relation, target)
        if case["expected"] == "absent":
            found = any(all(a == "*" or a == b for a, b in zip(key, edge)) for edge in present)
            negatives.append({"source": source, "target": target, "baseline_edge": found})
            continue
        if (source, target) in CUES and (case["expected"] == "known_missing" or key not in present):
            page, token = CUES[source, target]
            hits = [p for p in passages if p["page"] == page and token in p["text"]]
            if len(hits) != 1:
                raise ValueError(f"Expected one source cue for {source} on page {page}")
            passage = hits[0]
            matching = [
                u["id"]
                for u in units.values()
                if any(part["passage_id"] == passage["id"] for part in u["parts"])
            ]
            query = Query(
                case["expected"],
                passage["text"][:500],
                matching[0] if matching else "",
                page,
                ({"passage_id": passage["id"], "quote": passage["text"]},),
            )
        elif key in present:
            edge = present[key]
            anchors = tuple(edge["anchors"])
            unit_id = units_by_node[edge["source_key"]]["id"]
            query = Query(
                "present",
                " ".join(anchor["quote"] for anchor in anchors)[:500],
                unit_id,
                by_passage[anchors[0]["passage_id"]]["page"],
                anchors,
            )
        else:
            queries.append((source, target, None))
            continue
        queries.append((source, target, query))
    return queries, negatives, name


def rank_keyword(cache, key, query, chunk_count, limit):
    results = []
    seen = {query.unit_id}
    anchored = {anchor["passage_id"] for anchor in query.anchors}
    for row in cache.search(key, query.text, chunk_count):
        if row["unit_id"] in seen or anchored.intersection(anchor["passage_id"] for anchor in row["anchors"]):
            continue
        results.append(row)
        seen.add(row["unit_id"])
        if len(results) == limit:
            break
    return results


def audit(mode, data_dir, work_dir, model_dir):
    fixture = json.loads((ROOT / "examples/cpu-audit-cases.json").read_text())
    document, passages = paper_data(data_dir, fixture)
    cache = AnalysisCache(work_dir / "analysis.sqlite")
    if mode == "extraction":
        provider = OfflineProvider(cache=cache, semantic=(model_dir, work_dir / "embeddings.sqlite"))
        started = time.perf_counter()
        result, _ = provider.extract(passages)
        report = provider.semantic_report
        if report["status"] != "complete":
            raise RuntimeError(report)
        return {
            "mode": mode,
            "pages": document["pages"],
            "machine": platform.machine(),
            "wall_seconds": round(time.perf_counter() - started, 3),
            "peak_rss_mib": peak_rss(),
            "structural_cache_hit": provider.cache_info["hit"],
            "nodes": len(result.nodes),
            "edges": len(result.edges),
            **{k: v for k, v in report.items() if k != "suggestions"},
            "suggestion_groups": len(report["suggestions"]),
        }
    key = fingerprint(passages, "auto")
    analysis, cache_info = cache.get_or_build(key, lambda: analyze(passages))
    if mode == "prepare":
        return {"pages": document["pages"], "structural_analysis": cache_info}
    queries, negatives, name_unit = audit_queries(fixture["cases"], analysis, passages)
    units = {unit["id"]: unit for unit in analysis["units"]}
    selected_queries = review_queries(analysis, Extraction.model_validate(analysis["extraction"]))
    started = time.perf_counter()
    corpus = (
        Corpus(analysis, Encoder(model_dir), work_dir / "embeddings.sqlite") if mode == "semantic" else None
    )
    index_seconds = time.perf_counter() - started
    ranks = []
    for source, target, query in queries:
        if query is None:
            ranks.append({"source": source, "target": target, "status": "baseline_edge_unavailable"})
            continue
        hits = (
            corpus.rank(query, 10) if corpus else rank_keyword(cache, key, query, len(analysis["chunks"]), 10)
        )
        rank = next((i for i, hit in enumerate(hits, 1) if name_unit(units[hit["unit_id"]]) == target), None)
        cue_ids = {anchor["passage_id"] for anchor in query.anchors}
        auto_queried = bool(
            cue_ids.intersection(a["passage_id"] for q in selected_queries for a in q.anchors)
        )
        ranks.append(
            {
                "source": source,
                "target": target,
                "case": query.reason,
                "rank": rank,
                "source_cue_auto_selected": auto_queried,
            }
        )
    retrieval_seconds = time.perf_counter() - started - index_seconds
    auto_started = time.perf_counter()
    auto_hits = (
        sum(bool(corpus.rank(query, 2, min_score=MIN_SIMILARITY)) for query in selected_queries)
        if corpus
        else None
    )
    auto_seconds = time.perf_counter() - auto_started if corpus else None
    groups = {}
    for kind in ("present", "known_missing"):
        selected = [r for r in ranks if r.get("case") == kind]
        groups[kind] = {
            "scored": len(selected),
            "hit_at_3": sum((r["rank"] or 11) <= 3 for r in selected),
            "hit_at_10": sum(r["rank"] is not None for r in selected),
        }
    return {
        "mode": mode,
        "pages": document["pages"],
        "chunks": len(analysis["chunks"]),
        "machine": platform.machine(),
        "index_seconds": round(index_seconds, 3),
        "audit_retrieval_seconds": round(retrieval_seconds, 3),
        "peak_rss_mib": peak_rss(),
        "automatic_query_seconds": round(auto_seconds, 3) if auto_seconds is not None else None,
        "automatic_queries": dict(Counter(q.reason for q in selected_queries)),
        "automatic_queries_with_hits": auto_hits,
        "source_chunks_reused": corpus.cache_hits if corpus else None,
        "source_chunks_encoded": corpus.embedded_chunks if corpus else None,
        "source_windows_encoded": corpus.missing_windows if corpus else None,
        "embedding_cache_bytes": (work_dir / "embeddings.sqlite").stat().st_size if corpus else None,
        "groups": groups,
        "ranks": ranks,
        "negative_edge_controls": negatives,
    }


def peak_rss():
    raw_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(raw_rss / (1 << (20 if sys.platform == "darwin" else 10)), 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("prepare", "keyword", "semantic", "extraction"), required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path)
    args = parser.parse_args()
    if args.mode in ("semantic", "extraction") and args.model_dir is None:
        parser.error("--model-dir is required for semantic or extraction mode")
    print(json.dumps(audit(args.mode, args.data_dir, args.work_dir, args.model_dir), indent=2))
