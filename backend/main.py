import hashlib
import json
import os
import sqlite3
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pymupdf
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError

from .core.auth import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER,
    SESSION_COOKIE_NAME,
    extract_header_token,
    issue_session_cookies,
    load_or_create_auth_token,
    verify_auth_token,
    verify_csrf_token,
    verify_session_cookie,
)
from .core.locations import data_directory
from .core.models import (
    SCHEMA_VERSION,
    EdgeInput,
    Edit,
    ExtractionRequest,
    Knowledge,
    ManualNode,
    NodeType,
    Review,
    StrictModel,
    validate_relationship_roles,
)
from .core.parsing import normalize, parse_pdf
from .core.secrets import model_api_key_source
from .core.store import ALL_TABLES, DATABASE_VERSION, Store, dump, now, revision, uid, validated_table
from .extraction.duplicates import (
    existing_relationships,
    node_signature,
    relationship_signature,
    reviewed_matches,
)
from .extraction.pipeline import PIPELINE_VERSION
from .extraction.providers import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    CompatibleProvider,
    OfflineProvider,
    extraction_input,
    public_endpoint,
    validate_provenance,
)
from .extraction.retention import discard_superseded_extractions, saved_pending_matches, saved_proposals
from .retrieval.cache import AnalysisCache, cache_path
from .retrieval.semantic_model import model_directory, register_semantic_setup
from .retrieval.service import register_analysis
from .sources.citations import index_document, register_citations
from .sources.math_html import load_source, register_source_math
from .sources.tex import load_tex
from .sources.zotero import register_zotero
from .workspace.backups import register_backups
from .workspace.graph_editing import (
    active,
    add_connection,
    apply_node_presentation,
    archived,
    format_edge_record,
    load_customizations,
    node_record,
    register_graph_editing,
    save_presentation,
)
from .workspace.projects import register_projects

ROOT = Path(__file__).resolve().parents[1]
_MAX_NON_MULTIPART_BODY = 2 * 1024 * 1024
_APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


_AUTH_EXEMPT_PATHS = frozenset({"/api/auth/status", "/api/auth/session", "/api/auth/logout"})


class SessionLoginRequest(StrictModel):
    token: str = Field(min_length=1, max_length=512)


def create_app(
    data_dir: Path | None = None, *, allow_test_host: bool | None = None, require_auth: bool | None = None
):
    test_host_allowed = ("PYTEST_CURRENT_TEST" in os.environ) if allow_test_host is None else allow_test_host
    auth_required = ("PYTEST_CURRENT_TEST" not in os.environ) if require_auth is None else require_auth
    docs_enabled = os.getenv("AXIOM_ENABLE_DOCS", "").strip().lower() in {"1", "true", "yes"}
    app = FastAPI(
        title="Axiom local research workspace",
        version="0.1.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    store = Store(data_directory(data_dir))
    auth_token = load_or_create_auth_token(store.root)
    app.state.store = store
    app.state.auth_token = auth_token
    app.state.auth_required = auth_required
    page_cache: OrderedDict[tuple[str, int], bytes] = OrderedDict()
    page_cache_lock = threading.Lock()
    max_page_cache = 64

    def apply_security_headers(response: Response) -> Response:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response.headers.setdefault("Content-Security-Policy", _APP_CSP)
        return response

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Loopback binding plus Host/Origin/Fetch-Metadata and local session token checks guard the API.
        host = request.url.hostname
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        if test_host_allowed:
            allowed_hosts.add("testserver")
        if host not in allowed_hosts:
            return apply_security_headers(
                JSONResponse({"detail": "This app only serves local hosts"}, status_code=403)
            )
        if request.url.path.startswith("/api/"):
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
                return apply_security_headers(
                    JSONResponse({"detail": "Cross-site requests are disabled"}, status_code=403)
                )
        has_valid_header = verify_auth_token(extract_header_token(request.headers), auth_token)
        origin = request.headers.get("origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme != request.url.scheme or parsed.netloc != request.headers.get("host"):
                return apply_security_headers(
                    JSONResponse({"detail": "Cross-origin requests are disabled"}, status_code=403)
                )
        elif (
            not test_host_allowed
            and not has_valid_header
            and request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and request.url.path.startswith("/api/")
        ):
            return apply_security_headers(JSONResponse({"detail": "Missing Origin header"}, status_code=403))

        if (
            auth_required
            and request.url.path.startswith("/api/")
            and request.url.path not in _AUTH_EXEMPT_PATHS
            and not has_valid_header
        ):
            session_id = verify_session_cookie(auth_token, request.cookies.get(SESSION_COOKIE_NAME))
            if session_id is None:
                return apply_security_headers(
                    JSONResponse(
                        {"detail": "Authentication required"},
                        status_code=401,
                        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
                    )
                )
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not verify_csrf_token(
                auth_token, session_id, request.headers.get(CSRF_HEADER)
            ):
                return apply_security_headers(
                    JSONResponse(
                        {"detail": "Invalid or missing CSRF token"},
                        status_code=403,
                        headers={"Cache-Control": "no-store"},
                    )
                )

        content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if request.method in {"POST", "PUT", "PATCH"} and content_type != "multipart/form-data":
            raw_len = request.headers.get("content-length")
            if raw_len:
                try:
                    if int(raw_len) > _MAX_NON_MULTIPART_BODY:
                        return apply_security_headers(
                            JSONResponse({"detail": "Request body exceeds 2 MB limit"}, status_code=413)
                        )
                except ValueError:
                    return apply_security_headers(
                        JSONResponse({"detail": "Invalid Content-Length header"}, status_code=400)
                    )
            body = await request.body()
            if len(body) > _MAX_NON_MULTIPART_BODY:
                return apply_security_headers(
                    JSONResponse({"detail": "Request body exceeds 2 MB limit"}, status_code=413)
                )

        response = await call_next(request)
        return apply_security_headers(response)

    def require(db, table, entity):
        table_name = validated_table(table)
        row = db.execute(f"SELECT * FROM {table_name} WHERE id=?", (entity,)).fetchone()  # noqa: S608
        if row is None:
            raise HTTPException(404, "Record not found")
        return dict(row)

    def check_anchors(db, knowledge: Knowledge, document_id: str | None):
        for anchor in knowledge.anchors:
            passage = db.execute("SELECT * FROM passages WHERE id=?", (anchor.passage_id,)).fetchone()
            if not passage or (document_id and passage["document_id"] != document_id):
                raise HTTPException(422, "Source anchor must reference a passage in this document")
            if normalize(anchor.quote) not in normalize(passage["text"]):
                raise HTTPException(422, "Source quote is absent from cited passage")

    def check_edge(db, source, target, relation):
        a = json.loads(require(db, "nodes", source)["payload"])
        b = json.loads(require(db, "nodes", target)["payload"])
        try:
            validate_relationship_roles(a["type"], b["type"], relation)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def document_json(db, row):
        doc = dict(row)
        metadata = json.loads(doc["metadata"])
        doc["metadata"] = {k: v for k, v in metadata.items() if k != "raw_blocks"}
        doc["warnings"] = json.loads(doc["warnings"])
        doc["project_ids"] = [
            r[0]
            for r in db.execute("SELECT project_id FROM project_documents WHERE document_id=?", (doc["id"],))
        ]
        doc["candidates"] = db.execute(
            "SELECT count(*) FROM proposals p LEFT JOIN graph_customizations g ON g.entity_id=p.id WHERE p.document_id=? AND p.kind='node' AND p.status='pending' AND COALESCE(g.archived,0)=0",
            (doc["id"],),
        ).fetchone()[0]
        doc["reviewed"] = db.execute(
            "SELECT count(*) FROM nodes n LEFT JOIN graph_customizations g ON g.entity_id=n.id WHERE n.document_id=? AND n.proposal_id IS NOT NULL AND COALESCE(g.archived,0)=0",
            (doc["id"],),
        ).fetchone()[0]
        return doc

    def ingest(content, filename, bibliography=None):
        digest = hashlib.sha256(content).hexdigest()
        with store.connect() as db:
            existing = db.execute("SELECT * FROM documents WHERE sha256=?", (digest,)).fetchone()
            if existing:
                return document_json(db, existing)
        try:
            parsed = parse_pdf(content, filename)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if bibliography:
            parsed["metadata"]["pdf_extracted_title"] = parsed["title"]
            if bibliography.get("title"):
                parsed["title"] = bibliography["title"]
            if bibliography.get("authors"):
                parsed["authors"] = bibliography["authors"]
        doc_id = uid()
        with store.connect() as db:
            # Recheck after parsing, serialize same-content concurrent uploads.
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM documents WHERE sha256=?", (digest,)).fetchone()
            if existing:
                return document_json(db, existing)
            path = store.root / "documents" / f"{doc_id}.pdf"
            path.write_bytes(content)
            path.chmod(0o600)
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    doc_id,
                    digest,
                    filename,
                    parsed["title"],
                    parsed["authors"],
                    parsed["pages"],
                    dump(parsed["metadata"]),
                    dump(parsed["warnings"]),
                    now(),
                ),
            )
            for p in parsed["passages"]:
                db.execute(
                    "INSERT INTO passages VALUES (?,?,?,?,?)",
                    (p["id"], doc_id, p["page"], dump(p["bbox"]), p["text"]),
                )
            source = Knowledge(
                type=NodeType.source,
                statement=parsed["title"],
                notes="Local source document; source records carry no scientific validation.",
            ).model_dump(mode="json")
            db.execute(
                "INSERT INTO nodes VALUES (?,?,?,?,?,?)", (doc_id, doc_id, None, dump(source), 1, now())
            )
            revision(db, doc_id, "ingest", 1, None, source)
            index_document(db, doc_id)
            return document_json(db, require(db, "documents", doc_id))

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        has_valid_header = verify_auth_token(extract_header_token(request.headers), auth_token)
        authenticated = (
            (not auth_required)
            or has_valid_header
            or (verify_session_cookie(auth_token, request.cookies.get(SESSION_COOKIE_NAME)) is not None)
        )
        return JSONResponse(
            {"auth_required": auth_required, "authenticated": authenticated},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/auth/session")
    def create_session(body: SessionLoginRequest):
        if not verify_auth_token(body.token.strip(), auth_token):
            raise HTTPException(401, "Invalid session token")
        session_value, csrf_value = issue_session_cookies(auth_token)
        response = JSONResponse({"authenticated": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(SESSION_COOKIE_NAME, session_value, httponly=True, samesite="strict", path="/")
        response.set_cookie(CSRF_COOKIE_NAME, csrf_value, httponly=False, samesite="strict", path="/")
        return response

    @app.post("/api/auth/logout")
    def clear_session():
        response = JSONResponse({"authenticated": False}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(SESSION_COOKIE_NAME, path="/", samesite="strict")
        response.delete_cookie(CSRF_COOKIE_NAME, path="/", samesite="strict")
        return response

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "schema_version": SCHEMA_VERSION,
            "database_schema_version": DATABASE_VERSION,
            "application": "axiom",
            "pid": os.getpid(),
            "data_dir": str(store.root),
            "auth_required": auth_required,
            "model_key_source": model_api_key_source(),
            "model_configured": bool(os.getenv("AXIOM_MODEL_BASE_URL") and os.getenv("AXIOM_MODEL")),
            "model": os.getenv("AXIOM_MODEL", ""),
            "endpoint": public_endpoint(),
        }

    @app.get("/api/documents")
    def documents():
        with store.connect() as db:
            docs = db.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
            project_map: dict[str, list[str]] = {}
            for doc_id, proj_id in db.execute("SELECT document_id, project_id FROM project_documents"):
                project_map.setdefault(doc_id, []).append(proj_id)
            candidate_counts = {
                doc_id: count
                for doc_id, count in db.execute(
                    """SELECT p.document_id, count(*) FROM proposals p
                       LEFT JOIN graph_customizations g ON g.entity_id=p.id
                       WHERE p.kind='node' AND p.status='pending' AND COALESCE(g.archived,0)=0
                       GROUP BY p.document_id"""
                )
            }
            reviewed_counts = {
                doc_id: count
                for doc_id, count in db.execute(
                    """SELECT n.document_id, count(*) FROM nodes n
                       LEFT JOIN graph_customizations g ON g.entity_id=n.id
                       WHERE n.proposal_id IS NOT NULL AND COALESCE(g.archived,0)=0
                       GROUP BY n.document_id"""
                )
            }
            result = []
            for row in docs:
                doc = dict(row)
                metadata = json.loads(doc["metadata"])
                doc["metadata"] = {k: v for k, v in metadata.items() if k != "raw_blocks"}
                doc["warnings"] = json.loads(doc["warnings"])
                doc["project_ids"] = project_map.get(doc["id"], [])
                doc["candidates"] = candidate_counts.get(doc["id"], 0)
                doc["reviewed"] = reviewed_counts.get(doc["id"], 0)
                result.append(doc)
            return result

    @app.post("/api/documents", status_code=201)
    async def upload(file: UploadFile = File(...)):
        content = await file.read(25 * 1024 * 1024 + 1)
        if len(content) > 25 * 1024 * 1024:
            raise HTTPException(413, "PDFs must be 25 MB or smaller")
        return ingest(content, Path(file.filename or "paper.pdf").name)

    @app.post("/api/demo", status_code=201)
    def demo():
        path = ROOT / "examples" / "hensen-2015.pdf"
        if not path.exists():
            raise HTTPException(404, "Example PDF not installed. Import a local scientific PDF instead.")
        return ingest(path.read_bytes(), path.name)

    @app.get("/api/documents/{document_id}/pdf")
    def pdf(document_id: str):
        with store.connect() as db:
            doc = require(db, "documents", document_id)
        return FileResponse(
            store.root / "documents" / f"{doc['id']}.pdf",
            media_type="application/pdf",
            headers={
                "Content-Security-Policy": "sandbox",
                "Content-Disposition": 'inline; filename="document.pdf"',
            },
        )

    @app.get("/api/documents/{document_id}/passages")
    def passages(document_id: str):
        with store.connect() as db:
            require(db, "documents", document_id)
            return [
                {**dict(p), "bbox": json.loads(p["bbox"])}
                for p in db.execute(
                    "SELECT * FROM passages WHERE document_id=? ORDER BY page,rowid", (document_id,)
                )
            ]

    @app.get("/api/documents/{document_id}/pages/{page}/image")
    def page_image(document_id: str, page: int, request: Request):
        with store.connect() as db:
            doc = require(db, "documents", document_id)
        if page < 1 or page > doc["pages"]:
            raise HTTPException(404, "Page not found")
        etag = f'"{doc["sha256"]}-p{page}-s15"'
        headers = {"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable"}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        cache_key = (doc["sha256"], page)
        with page_cache_lock:
            cached = page_cache.get(cache_key)
            if cached is not None:
                page_cache.move_to_end(cache_key)
                return Response(cached, media_type="image/png", headers=headers)
        with pymupdf.open(store.root / "documents" / f"{document_id}.pdf") as pdf:
            pix = pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False)
            png = pix.tobytes("png")
        with page_cache_lock:
            page_cache[cache_key] = png
            page_cache.move_to_end(cache_key)
            if len(page_cache) > max_page_cache:
                page_cache.popitem(last=False)
        return Response(png, media_type="image/png", headers=headers)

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
                    from .extraction.providers import chunked_extraction_windows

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

    @app.get("/api/graph")
    def graph(document_id: str | None = None, q: str = ""):
        with store.connect() as db:
            if document_id is not None:
                retained_runs = {
                    r["id"]
                    for r in db.execute(
                        "SELECT id FROM runs WHERE status='superseded' AND document_id=?", (document_id,)
                    )
                }
                node_rows = db.execute("SELECT * FROM nodes WHERE document_id=?", (document_id,)).fetchall()
                proposal_node_rows = db.execute(
                    "SELECT * FROM proposals WHERE document_id=? AND kind='node' AND status='pending'",
                    (document_id,),
                ).fetchall()
            else:
                retained_runs = {r["id"] for r in db.execute("SELECT id FROM runs WHERE status='superseded'")}
                node_rows = db.execute("SELECT * FROM nodes").fetchall()
                proposal_node_rows = db.execute(
                    "SELECT * FROM proposals WHERE kind='node' AND status='pending'"
                ).fetchall()

            customs = load_customizations(db, document_id)

            def is_archived(entity_id):
                return bool((customs.get(entity_id) or {}).get("archived"))

            nodes = []
            for row in node_rows:
                if is_archived(row["id"]):
                    continue
                data = json.loads(row["payload"])
                nodes.append(
                    apply_node_presentation(
                        {
                            **dict(row),
                            **data,
                            "payload": None,
                            "candidate": False,
                            "review_status": "accepted",
                        },
                        customs.get(row["id"]),
                    )
                )
            for row in proposal_node_rows:
                if is_archived(row["id"]):
                    continue
                nodes.append(
                    apply_node_presentation(
                        {
                            **dict(row),
                            **json.loads(row["payload"]),
                            "payload": None,
                            "candidate": True,
                            "review_status": "pending",
                            "retained": row["run_id"] in retained_runs,
                        },
                        customs.get(row["id"]),
                    )
                )
            if q:
                needle = q.casefold()
                nodes = [n for n in nodes if needle in dump(n).casefold()]

            ids = {n["id"] for n in nodes}
            node_docs = {n["id"]: n["document_id"] for n in nodes}

            if document_id is not None:
                edge_rows = db.execute(
                    "SELECT e.* FROM edges e JOIN nodes n ON n.id=e.source WHERE n.document_id=?",
                    (document_id,),
                ).fetchall()
                proposal_edge_rows = db.execute(
                    "SELECT * FROM proposals WHERE document_id=? AND kind='edge' AND status='pending'",
                    (document_id,),
                ).fetchall()
            else:
                edge_rows = db.execute("SELECT * FROM edges").fetchall()
                proposal_edge_rows = db.execute(
                    "SELECT * FROM proposals WHERE kind='edge' AND status='pending'"
                ).fetchall()

            accepted_edges = [
                row
                for row in edge_rows
                if row["source"] in ids and row["target"] in ids and not is_archived(row["id"])
            ]
            proposal_ids = sorted({row["proposal_id"] for row in accepted_edges if row["proposal_id"]})
            origin_proposals: dict[str, dict] = {}
            for i in range(0, len(proposal_ids), 900):
                chunk = proposal_ids[i : i + 900]
                placeholders = ",".join("?" for _ in chunk)
                for pr in db.execute(
                    f"SELECT id, payload, version FROM proposals WHERE id IN ({placeholders})",  # noqa: S608
                    chunk,
                ):
                    origin_proposals[pr["id"]] = dict(pr)

            edges = [
                format_edge_record(
                    dict(row),
                    pending=False,
                    meta=customs.get(row["id"]),
                    origin_proposal=origin_proposals.get(row["proposal_id"]) if row["proposal_id"] else None,
                    document_id=node_docs[row["source"]],
                )
                for row in accepted_edges
            ]
            for row in proposal_edge_rows:
                if is_archived(row["id"]):
                    continue
                data = json.loads(row["payload"])
                if data["source"] in ids and data["target"] in ids:
                    edges.append(
                        {
                            **format_edge_record(
                                dict(row),
                                pending=True,
                                meta=customs.get(row["id"]),
                                origin_proposal=None,
                                document_id=node_docs[data["source"]],
                            ),
                            "retained": row["run_id"] in retained_runs,
                        }
                    )
            for node in nodes:
                if node["candidate"] and node["document_id"] in ids:
                    edges.append(
                        {
                            "id": f"provenance-{node['id']}",
                            "source": node["id"],
                            "target": node["document_id"],
                            "type": "reported_in",
                            "candidate": True,
                            "structural": True,
                        }
                    )
            return {"nodes": nodes, "edges": edges}

    @app.post("/api/proposals/{proposal_id}/review")
    def review_proposal(proposal_id: str, body: Review):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = require(db, "proposals", proposal_id)
            active(db, proposal_id)
            if row["status"] != "pending" or row["version"] != body.expected_version:
                raise HTTPException(409, "This proposal has changed. Refresh before reviewing.")
            before = json.loads(row["payload"])
            if row["kind"] == "edge":
                active(db, before["source"])
                active(db, before["target"])
            after = before
            if body.action == "accept":
                if row["kind"] == "node":
                    original = Knowledge.model_validate(before)
                    knowledge = body.knowledge or original
                    if (
                        knowledge.original_statement != original.original_statement
                        or knowledge.anchors != original.anchors
                    ):
                        raise HTTPException(
                            422,
                            "Original source statements and extraction anchors are immutable; edit the canonical statement or add a note instead",
                        )
                    check_anchors(db, knowledge, row["document_id"])
                    after = knowledge.model_dump(mode="json")
                    db.execute(
                        "INSERT INTO nodes VALUES (?,?,?,?,?,?)",
                        (
                            proposal_id,
                            row["document_id"],
                            proposal_id,
                            dump(after),
                            row["version"] + 1,
                            now(),
                        ),
                    )
                    db.execute(
                        "INSERT INTO edges VALUES (?,?,?,?,?,?,?)",
                        (
                            uid(),
                            proposal_id,
                            row["document_id"],
                            "reported_in",
                            "Anchored to the imported document; this is provenance, not scientific support.",
                            None,
                            now(),
                        ),
                    )
                else:
                    if body.knowledge:
                        raise HTTPException(422, "Edge review cannot include node content")
                    for endpoint in (before["source"], before["target"]):
                        if not db.execute("SELECT id FROM nodes WHERE id=?", (endpoint,)).fetchone():
                            raise HTTPException(
                                422, "Accept both endpoint nodes before accepting this relationship"
                            )
                    check_edge(db, before["source"], before["target"], before["type"])
                    try:
                        db.execute(
                            "INSERT INTO edges VALUES (?,?,?,?,?,?,?)",
                            (
                                proposal_id,
                                before["source"],
                                before["target"],
                                before["type"],
                                before["rationale"],
                                proposal_id,
                                now(),
                            ),
                        )
                    except sqlite3.IntegrityError as exc:
                        raise HTTPException(409, "This relationship already exists") from exc
            db.execute(
                "UPDATE proposals SET status=?,version=version+1 WHERE id=?",
                ("accepted" if body.action == "accept" else "rejected", proposal_id),
            )
            revision(db, proposal_id, body.action, row["version"] + 1, before, after, body.note)
        return {"id": proposal_id, "action": body.action}

    @app.patch("/api/nodes/{node_id}")
    def edit_node(node_id: str, body: Edit):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
            pending = False
            if row is None:
                row = db.execute(
                    "SELECT * FROM proposals WHERE id=? AND kind='node' AND status='pending'", (node_id,)
                ).fetchone()
                pending = True
            if row is None:
                raise HTTPException(404, "This claim is no longer available; refresh the graph")
            active(db, node_id)
            if row["version"] != body.expected_version:
                raise HTTPException(409, "This node has changed. Refresh before saving.")
            before = json.loads(row["payload"])
            if before["type"] == "source":
                raise HTTPException(422, "Source records are immutable")
            after = body.knowledge.model_dump(mode="json")
            if after["type"] == "source":
                raise HTTPException(422, "Import a PDF to create a source record")
            if (
                before["original_statement"] != after["original_statement"]
                or before["anchors"] != after["anchors"]
            ):
                raise HTTPException(422, "Source statement and extraction anchors are immutable")
            check_anchors(db, body.knowledge, row["document_id"])
            if before["type"] != after["type"]:
                connected = [
                    dict(e)
                    for e in db.execute("SELECT * FROM edges WHERE source=? OR target=?", (node_id, node_id))
                ]
                for row_edge in db.execute(
                    "SELECT id,payload FROM proposals WHERE kind='edge' AND status='pending'"
                ):
                    data_edge = json.loads(row_edge["payload"])
                    if node_id in (data_edge["source"], data_edge["target"]):
                        connected.append({"id": row_edge["id"], **data_edge})
                for edge in connected:
                    if (
                        archived(db, edge["id"])
                        or archived(db, edge["source"])
                        or archived(db, edge["target"])
                    ):
                        continue
                    other_id = edge["target"] if edge["source"] == node_id else edge["source"]
                    other = node_record(db, other_id)["type"]
                    a, b = (after["type"], other) if edge["source"] == node_id else (other, after["type"])
                    try:
                        validate_relationship_roles(a, b, edge["type"])
                    except ValueError as exc:
                        raise HTTPException(
                            422, f"This type conflicts with an existing {edge['type']} connection: {exc}"
                        ) from exc
            version = row["version"] + 1
            if pending:
                db.execute(
                    "UPDATE proposals SET payload=?,version=? WHERE id=?", (dump(after), version, node_id)
                )
            else:
                db.execute("UPDATE nodes SET payload=?,version=? WHERE id=?", (dump(after), version, node_id))
            revision(
                db,
                node_id,
                "edit_proposal" if pending else "edit",
                version,
                before,
                after,
                body.note.strip() or "Saved canonical knowledge edits",
            )
            if body.presentation:
                save_presentation(db, {**dict(row), **after}, body.presentation)
        return {"id": node_id, "version": version, "candidate": pending}

    @app.post("/api/edges", status_code=201)
    def add_edge(body: EdgeInput):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return add_connection(db, body)

    @app.post("/api/nodes", status_code=201)
    def add_node(body: ManualNode):
        if body.knowledge.type == NodeType.source:
            raise HTTPException(422, "Import a PDF to create a source record")
        with store.connect() as db:
            if body.document_id:
                require(db, "documents", body.document_id)
            check_anchors(db, body.knowledge, body.document_id)
            entity = uid()
            payload = body.knowledge.model_dump(mode="json")
            db.execute(
                "INSERT INTO nodes VALUES (?,?,?,?,?,?)",
                (entity, body.document_id, None, dump(payload), 1, now()),
            )
            revision(db, entity, "create", 1, None, payload, "Human-created knowledge")
            if body.presentation:
                save_presentation(
                    db, {"id": entity, "document_id": body.document_id, **payload}, body.presentation
                )
        return {"id": entity}

    @app.get("/api/history/{entity_id}")
    def history(entity_id: str):
        with store.connect() as db:
            return [
                {
                    **dict(r),
                    "before": json.loads(r["before"]) if r["before"] else None,
                    "after": json.loads(r["after"]),
                }
                for r in db.execute(
                    "SELECT * FROM revisions WHERE entity_id=? ORDER BY created_at,rowid", (entity_id,)
                )
            ]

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

    @app.get("/api/export")
    def export():
        with store.connect() as db:
            result = {
                "format": "axiom-knowledge-graph",
                "schema_version": "3.0",
                "exported_at": now(),
                "tables": {
                    table: [
                        dict(r)
                        for r in db.execute(f"SELECT * FROM {validated_table(table)}")  # noqa: S608
                    ]
                    for table in ALL_TABLES
                },
                "documents_included": False,
                "source_math_files_included": False,
                "note": "JSON includes text, source anchors, proposals, extraction artifacts and history. Back up the full data directory for PDF bytes and imported source-math snapshots.",
            }
            return JSONResponse(
                result, headers={"Content-Disposition": 'attachment; filename="axiom-graph.json"'}
            )

    add_to_project = register_projects(app, store)
    register_zotero(app, store, ingest, add_to_project)
    register_citations(app, store)
    register_analysis(app, store)
    register_semantic_setup(app, store)
    register_source_math(app, store)
    register_backups(app, store)
    register_graph_editing(app, store)
    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


# Uvicorn uses backend.main:create_app --factory. Importing this module does not
# create databases or touch a user's real workspace (important for tests/tools).
