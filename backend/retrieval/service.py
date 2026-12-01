"""Read-only source analysis previews, BM25/scattered-support retrieval, and opt-in link proposals."""

import json
from collections import defaultdict, deque

from fastapi import Body, HTTPException, Query
from pydantic import Field

from ..core.models import Extraction, StrictModel
from ..core.store import dump, now, revision, uid
from ..extraction.pipeline import analyze, fingerprint
from .cache import AnalysisCache, cache_path
from .semantic_retrieval import SUPPORT_VERSION, offline_support_evidence

PROFILES = {"auto", "proof", "derivation", "experimental", "mixed"}


class SupportProposalRequest(StrictModel):
    profile: str = "auto"
    min_score: float = Field(default=0.65, ge=0.4, le=1.0)
    max_per_source: int = Field(default=2, ge=1, le=4)
    max_total: int = Field(default=20, ge=1, le=50)
    source_node_id: str | None = None


def propose_support_links(
    db,
    document_id: str,
    report: dict,
    *,
    min_score: float = 0.65,
    max_per_source: int = 2,
    max_total: int = 20,
    source_node_id: str | None = None,
) -> dict:
    """Create non-duplicate pending inferred `requires` proposals from high-scoring support bundles."""
    run_row = (
        db.execute(
            "SELECT id FROM runs WHERE document_id=? AND status='complete' ORDER BY created_at DESC LIMIT 1",
            (document_id,),
        ).fetchone()
        or db.execute(
            "SELECT id FROM runs WHERE document_id=? ORDER BY created_at DESC LIMIT 1",
            (document_id,),
        ).fetchone()
    )
    if run_row:
        active_run_id = run_row["id"]
    else:
        active_run_id = uid()
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
            (
                active_run_id,
                document_id,
                "offline",
                "complete",
                dump({"mode": "support_proposal"}),
                "[]",
                None,
                None,
                now(),
            ),
        )

    retained_runs = {
        r["id"]
        for r in db.execute("SELECT id FROM runs WHERE document_id=? AND status='superseded'", (document_id,))
    }
    archived = {
        r["entity_id"]
        for r in db.execute("SELECT entity_id, payload FROM graph_customizations")
        if json.loads(r["payload"]).get("archived")
    }

    active_nodes: list[dict] = []
    for row in db.execute("SELECT id, payload FROM nodes WHERE document_id=?", (document_id,)):
        if row["id"] in archived:
            continue
        data = json.loads(row["payload"])
        if data.get("type") != "source":
            active_nodes.append({"id": row["id"], **data})
    for row in db.execute(
        "SELECT id, payload, run_id FROM proposals WHERE document_id=? AND kind='node' AND status='pending'",
        (document_id,),
    ):
        if row["id"] in archived:
            continue
        if row["run_id"] != active_run_id and row["run_id"] not in retained_runs:
            continue
        data = json.loads(row["payload"])
        if data.get("type") != "source":
            active_nodes.append({"id": row["id"], **data})

    by_passage: dict[str, list[dict]] = defaultdict(list)
    for node in active_nodes:
        for anchor in node.get("anchors") or []:
            pid = anchor.get("passage_id")
            if pid:
                by_passage[pid].append(node)

    def _resolve_node(anchors: list[dict]) -> str | None:
        pids = [a.get("passage_id") for a in anchors if a.get("passage_id")]
        candidates: list[dict] = []
        seen_ids: set[str] = set()
        for pid in pids:
            for cand in by_passage.get(pid, ()):
                if cand["id"] not in seen_ids:
                    seen_ids.add(cand["id"])
                    candidates.append(cand)
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]["id"]
        quotes = [str(a.get("quote") or "").strip().lower() for a in anchors if a.get("quote")]
        for cand in candidates:
            node_texts = [
                str(a.get("quote") or "").strip().lower() for a in cand.get("anchors") or [] if a.get("quote")
            ]
            orig = str(cand.get("original_statement") or "").strip().lower()
            if orig:
                node_texts.append(orig)
            for q in quotes:
                if q and any(q in nt or nt in q for nt in node_texts if nt):
                    return cand["id"]
        return candidates[0]["id"]

    existing_pairs: set[tuple[str, str]] = set()
    adj: dict[str, set[str]] = defaultdict(set)
    for row in db.execute("SELECT id, source, target, type FROM edges"):
        if row["id"] in archived or row["type"] == "reported_in":
            continue
        existing_pairs.add((row["source"], row["target"]))
        existing_pairs.add((row["target"], row["source"]))
        adj[row["source"]].add(row["target"])
    for row in db.execute("SELECT id, payload FROM proposals WHERE kind='edge' AND status='pending'"):
        if row["id"] in archived:
            continue
        p = json.loads(row["payload"])
        if p.get("type") == "reported_in":
            continue
        existing_pairs.add((p["source"], p["target"]))
        existing_pairs.add((p["target"], p["source"]))
        adj[p["source"]].add(p["target"])

    def _reaches(start: str, target: str) -> bool:
        visited = {start}
        queue = deque([start])
        while queue:
            cur = queue.popleft()
            if cur == target:
                return True
            for nxt in adj.get(cur, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        return False

    proposed = 0
    skipped = 0
    per_source: dict[str, int] = defaultdict(int)
    created: list[dict] = []

    for suggestion in report.get("suggestions") or []:
        if proposed >= max_total:
            break
        src_anchors = suggestion.get("anchors") or []
        src_id = _resolve_node(src_anchors)
        if not src_id or (source_node_id and src_id != source_node_id):
            continue
        matches = sorted(
            suggestion.get("matches") or [],
            key=lambda m: (-float(m.get("score", 0.0)), str(m.get("unit_id", ""))),
        )
        for match in matches:
            if proposed >= max_total or per_source[src_id] >= max_per_source:
                break
            score = float(match.get("score", 0.0))
            if match.get("cycle_warning") or score < min_score:
                continue
            tgt_anchors = match.get("anchors") or []
            tgt_id = _resolve_node(tgt_anchors)
            if not tgt_id or tgt_id == src_id:
                continue
            if (src_id, tgt_id) in existing_pairs or _reaches(tgt_id, src_id):
                skipped += 1
                continue
            anchors = src_anchors[:1] + tgt_anchors[:1]
            if not anchors:
                continue
            channels = ", ".join(match.get("channels") or ["ppr"])
            facet_part = f"; facet: {match['facet']}" if match.get("facet") else ""
            rationale = (
                f"Suggested by offline scattered-support retrieval (score {score:.2f}; "
                f"channels: {channels}{facet_part}). Review source passages before accepting."
            )
            payload = {
                "source": src_id,
                "target": tgt_id,
                "type": "requires",
                "rationale": rationale,
                "anchors": anchors,
                "origin": "scattered_support",
                "inferred": True,
            }
            prop_id = uid()
            db.execute(
                "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?)",
                (prop_id, document_id, active_run_id, "edge", dump(payload), "pending", 1, now()),
            )
            revision(db, prop_id, "propose", 1, None, payload)
            existing_pairs.add((src_id, tgt_id))
            existing_pairs.add((tgt_id, src_id))
            adj[src_id].add(tgt_id)
            per_source[src_id] += 1
            proposed += 1
            created.append(
                {
                    "id": prop_id,
                    "source": src_id,
                    "target": tgt_id,
                    "type": "requires",
                    "score": score,
                }
            )

    return {"proposed": proposed, "skipped": skipped, "min_score": min_score, "proposals": created}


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

    @app.post("/api/documents/{document_id}/analysis/support/propose")
    def propose_support(
        document_id: str,
        body: SupportProposalRequest = Body(default_factory=SupportProposalRequest),
    ):
        try:
            data, info, cache = document_analysis(store, document_id, body.profile)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        report, _ = cache.get_or_build_support(
            info["key"],
            SUPPORT_VERSION,
            lambda: offline_support_evidence(data, Extraction.model_validate(data["extraction"])),
        )
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT id FROM documents WHERE id=?", (document_id,)).fetchone():
                raise HTTPException(404, "Paper not found")
            return propose_support_links(
                db,
                document_id,
                report,
                min_score=body.min_score,
                max_per_source=body.max_per_source,
                max_total=body.max_total,
                source_node_id=body.source_node_id,
            )
