"""Extraction execution and run history routes."""

import json
import os

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from ..core.models import SCHEMA_VERSION, ExtractionRequest
from ..core.parsing import normalize
from ..core.store import dump, now, revision, uid
from ..extraction.duplicates import (
    existing_relationships,
    node_signature,
    relationship_signature,
    reviewed_matches,
)
from ..extraction.pipeline import PIPELINE_VERSION
from ..extraction.providers import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    CompatibleProvider,
    OfflineProvider,
    chunked_extraction_windows,
    extraction_input,
    public_endpoint,
    validate_provenance,
)
from ..extraction.retention import discard_superseded_extractions, saved_pending_matches, saved_proposals
from ..retrieval.cache import AnalysisCache, cache_path
from ..retrieval.semantic_model import model_directory
from ..sources.math_html import load_source
from ..sources.tex import load_tex
from .common import require


def register_extraction(app, store) -> None:
    """Register document extraction and run-history endpoints."""

    @app.post("/api/documents/{document_id}/extract")
    def extract(document_id: str, body: ExtractionRequest):
        if body.mode == "model" and not body.allow_transmission:
            raise HTTPException(
                422, "Explicit consent is required to send document passages to a model endpoint"
            )
        with store.connect() as db:
            require(db, "documents", document_id)
            all_passages = [
                dict(p)
                for p in db.execute(
                    "SELECT * FROM passages WHERE document_id=? ORDER BY page,rowid", (document_id,)
                )
            ]
        all_text_blocks = [{"id": p["id"], "page": p["page"], "text": p["text"]} for p in all_passages]
        total_chars = sum(len(p["text"]) for p in all_text_blocks)
        chunked_model = body.mode == "model" and total_chars > 36000
        supplied = (
            all_text_blocks
            if chunked_model
            else extraction_input(all_passages)
            if body.mode == "model"
            else all_text_blocks
        )
        run_id = uid()
        config = {
            "schema_version": SCHEMA_VERSION,
            "prompt_version": PROMPT_VERSION,
            "system_prompt": SYSTEM_PROMPT if body.mode == "model" else None,
            "model": os.getenv("AXIOM_MODEL", "") if body.mode == "model" else PIPELINE_VERSION,
            "paper_kind_requested": body.paper_kind,
            "selection_strategy": (
                "chunked-hybrid-v1"
                if chunked_model
                else "structure-aware-v1"
                if body.mode == "model"
                else "all-parsed-passages"
            ),
            "endpoint": public_endpoint() if body.mode == "model" else "local",
            "temperature": None
            if os.getenv("AXIOM_MODEL_TEMPERATURE", "0").strip().lower() in {"none", "auto", ""}
            else 0,
            "allow_transmission": body.allow_transmission,
            "passage_count": len(supplied),
            "total_passages": len(all_passages),
            "coverage": "partial" if len(supplied) < len(all_passages) else "all_text_blocks",
        }
        with store.connect() as db:
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, document_id, body.mode, "running", dump(config), dump(supplied), None, None, now()),
            )
        raw = None
        provider = None
        try:
            if body.mode == "model":
                provider = CompatibleProvider(body.paper_kind)
                if chunked_model:
                    skeleton_res, _ = OfflineProvider(
                        body.paper_kind, cache=AnalysisCache(cache_path(store.root))
                    ).extract(all_text_blocks)
                    skeleton = [
                        {"type": n.type.value, "statement": n.statement[:200]}
                        for n in skeleton_res.nodes[:40]
                    ]
                    config["window_count"] = len(chunked_extraction_windows(supplied))
                    result, raw = provider.extract_chunked(supplied, skeleton=skeleton)
                else:
                    result, raw = provider.extract(supplied)
            else:
                tex_source = None
                config["use_tex_references"] = body.use_tex_references
                if body.use_tex_references:
                    try:
                        tex_source = load_tex(store, document_id)
                    except ValueError as exc:
                        config["source_tex"] = {"error": str(exc)}
                provider = OfflineProvider(
                    body.paper_kind,
                    cache=AnalysisCache(cache_path(store.root)),
                    math_source=load_source(store, document_id),
                    tex_source=tex_source,
                    semantic=(
                        model_directory(store.root),
                        cache_path(store.root).with_name("semantic-embeddings.sqlite"),
                    )
                    if body.use_semantic_retrieval
                    else None,
                )
                result, raw = provider.extract(supplied)
            validate_provenance(result, supplied)
            with store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                ids = {}
                reviewed = reviewed_matches(db, document_id)
                saved_rows, saved_ids = saved_proposals(db, document_id)
                prior_edits = saved_pending_matches(db, saved_rows, saved_ids)
                matching_candidates = {}
                new_nodes = 0
                reused_node_ids = set()
                existing = db.execute(
                    "SELECT id,payload FROM nodes WHERE document_id=?", (document_id,)
                ).fetchall()
                statements = {}
                for row in existing:
                    statement = normalize(json.loads(row["payload"])["statement"]).casefold()
                    statements.setdefault(statement, []).append(row["id"])
                for node in result.nodes:
                    data = node.model_dump(mode="json", exclude={"key"})
                    signature = node_signature(data)
                    match = reviewed.get(signature) or prior_edits.get(signature)
                    if match:
                        ids[node.key] = match
                        reused_node_ids.add(match)
                        continue
                    if signature in matching_candidates:
                        ids[node.key] = matching_candidates[signature]
                        continue
                    ids[node.key] = uid()
                    if signature is not None:
                        matching_candidates[signature] = ids[node.key]
                    statement = normalize(data["statement"]).casefold()
                    duplicates = statements.setdefault(statement, [])
                    if duplicates:
                        data["notes"] += (
                            f"\nPossible exact-text duplicates: {', '.join(duplicates[:5])}. Compare conditions before resolving; nothing was merged."
                        )
                    db.execute(
                        "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?)",
                        (ids[node.key], document_id, run_id, "node", dump(data), "pending", 1, now()),
                    )
                    revision(db, ids[node.key], "propose", 1, None, data)
                    duplicates.append(ids[node.key])
                    new_nodes += 1
                known_relationships = existing_relationships(db, document_id)
                new_edges = 0
                for edge in result.edges:
                    inferred_alias = edge.rationale.startswith("Inferred named-result dependency:")
                    data = {
                        "source": ids[edge.source_key],
                        "target": ids[edge.target_key],
                        "type": edge.type.value,
                        "rationale": edge.rationale,
                        "anchors": [a.model_dump() for a in edge.anchors],
                        "origin": "extraction_inferred" if inferred_alias else "extraction",
                        "inferred": inferred_alias,
                    }
                    signature = relationship_signature(data)
                    if data["source"] == data["target"] or signature in known_relationships:
                        continue
                    proposal_id = uid()
                    db.execute(
                        "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?)",
                        (proposal_id, document_id, run_id, "edge", dump(data), "pending", 1, now()),
                    )
                    revision(db, proposal_id, "propose", 1, None, data)
                    known_relationships.add(signature)
                    new_edges += 1
                if body.mode == "offline" and provider.analysis:
                    analysis = provider.analysis
                    config["analysis"] = {
                        "version": analysis["version"],
                        "nlp": analysis["nlp"],
                        "stats": analysis["stats"],
                        "cache": provider.cache_info,
                        "diagnostics": analysis["diagnostics"],
                        "manifest": [
                            {
                                "id": u["id"],
                                "role": u["role"],
                                "label": u["label"],
                                "scope": u["scope"],
                                "section": u["section"],
                                "goal": u["goal"],
                                "goal_kind": u["goal_kind"],
                                "parts": [
                                    {k: p[k] for k in ("passage_id", "start", "end", "page")}
                                    for p in u["parts"]
                                ],
                            }
                            for u in analysis["units"]
                        ],
                    }
                    if analysis.get("source_math"):
                        config["source_math"] = analysis["source_math"]
                    if provider.tex_report:
                        config["source_tex"] = provider.tex_report
                    if provider.semantic_report:
                        config["semantic"] = provider.semantic_report
                config["paper_kind"] = result.paper_kind
                config["relationship_count"] = new_edges
                config["reused_node_count"] = len(reused_node_ids)
                db.execute(
                    "UPDATE runs SET status='complete', output=?,config=? WHERE id=?",
                    (raw, dump(config), run_id),
                )
                discard_superseded_extractions(db, document_id)
            return {
                "id": run_id,
                "count": new_nodes,
                "edges": new_edges,
                "reused_nodes": len(reused_node_ids),
                "limitations": result.limitations,
                "paper_kind": result.paper_kind,
                "coverage": config["coverage"],
                "source_tex": config.get("source_tex"),
                "semantic": {key: value for key, value in config["semantic"].items() if key != "suggestions"}
                if "semantic" in config
                else None,
            }
        except (ValueError, ValidationError, KeyError, IndexError, TypeError, httpx.HTTPError) as exc:
            # Never expose upstream response bodies or credentials to the browser.
            message = (
                str(exc)
                if isinstance(exc, ValueError) and not isinstance(exc, ValidationError)
                else f"Model output or request failed validation ({type(exc).__name__})"
            )
            raw = getattr(provider, "last_raw", raw)
            with store.connect() as db:
                db.execute(
                    "UPDATE runs SET status='failed', output=?, error=? WHERE id=?", (raw, message, run_id)
                )
            raise HTTPException(422, message) from exc

    @app.get("/api/documents/{document_id}/runs")
    def runs(document_id: str):
        with store.connect() as db:
            return [
                {**dict(r), "config": json.loads(r["config"]), "input": json.loads(r["input"])}
                for r in db.execute(
                    """SELECT * FROM runs WHERE document_id=? AND status!='superseded'
                                           ORDER BY created_at DESC,rowid DESC""",
                    (document_id,),
                )
            ]
