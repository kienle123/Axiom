"""Read-only source analysis previews and BM25/scattered-support retrieval."""

from fastapi import HTTPException, Query

from .analysis_cache import AnalysisCache, cache_path
from .models import Extraction
from .offline_pipeline import analyze, fingerprint
from .semantic_retrieval import SUPPORT_VERSION, offline_support_evidence

PROFILES = {"auto", "proof", "derivation", "experimental", "mixed"}


def document_analysis(store, document_id, profile="auto"):
    if profile not in PROFILES:
        raise HTTPException(422, "Unknown paper structure")
    with store.connect() as db:
        if not db.execute("SELECT id FROM documents WHERE id=?", (document_id,)).fetchone():
            raise HTTPException(404, "Paper not found")
        passages = [
            dict(p)
            for p in db.execute(
                "SELECT id,page,text FROM passages WHERE document_id=? ORDER BY page,rowid", (document_id,)
            )
        ]
    cache = AnalysisCache(cache_path(store.root))
    key = fingerprint(passages, profile)
    data, info = cache.get_or_build(key, lambda: analyze(passages, profile))
    return data, info, cache


def register_analysis(app, store):
    @app.get("/api/documents/{document_id}/analysis")
    def preview(document_id: str, profile: str = "auto", limit: int = Query(default=50, ge=1, le=300)):
        try:
            data, info, cache = document_analysis(store, document_id, profile)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {
            "version": data["version"],
            "nlp": data["nlp"],
            "stats": data["stats"],
            "cache": {**info, "path": str(cache.path)},
            "limitations": data["extraction"]["limitations"],
            "diagnostics": data["diagnostics"][:limit],
            "total_diagnostics": len(data["diagnostics"]),
            "units": [
                {
                    "id": u["id"],
                    "role": u["role"],
                    "label": u["label"],
                    "page": u["page"],
                    "section": u["section"],
                    "scope": u["scope"],
                    "incomplete": u["incomplete"],
                    "parts": len(u["parts"]),
                }
                for u in data["units"]
            ],
        }

    @app.get("/api/documents/{document_id}/analysis/search")
    def search(
        document_id: str,
        q: str = Query(min_length=1, max_length=500),
        profile: str = "auto",
        limit: int = Query(default=12, ge=1, le=40),
    ):
        try:
            data, info, cache = document_analysis(store, document_id, profile)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {
            "query": q,
            "method": "SQLite FTS5 BM25 (normalized)",
            "results": cache.search(info["key"], q, limit),
            "notice": "Relevance ranking retrieves source context; it does not establish a scientific dependency.",
        }

    @app.get("/api/documents/{document_id}/analysis/support")
    def support_bundles(document_id: str, profile: str = "auto"):
        try:
            data, info, cache = document_analysis(store, document_id, profile)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        report, hit = cache.get_or_build_support(
            info["key"],
            SUPPORT_VERSION,
            lambda: offline_support_evidence(data, Extraction.model_validate(data["extraction"])),
        )
        return {
            **report,
            "cached": hit,
            "notice": "Scattered-support bundles retrieve multi-hop context for human review; they do not establish scientific dependencies.",
        }
