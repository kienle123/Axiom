"""Document ingestion, listing, passage lookup, and sandboxed PDF/page serving."""

import hashlib
import json
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

from ..core.models import Knowledge, NodeType
from ..core.parsing import parse_pdf
from ..core.pdf_worker import run_render_page
from ..core.store import dump, now, revision, uid
from ..sources.citations import index_document
from .common import require


def register_documents(app, store, root: Path):
    """Register document ingestion, PDF serving, and cached page-image rendering routes."""
    page_cache: OrderedDict[tuple[str, int], bytes] = OrderedDict()
    page_cache_lock = threading.Lock()
    max_page_cache = 64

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
        path = root / "examples" / "hensen-2015.pdf"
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
        try:
            png = run_render_page(store.root / "documents" / f"{document_id}.pdf", page, scale=1.5)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        with page_cache_lock:
            page_cache[cache_key] = png
            page_cache.move_to_end(cache_key)
            if len(page_cache) > max_page_cache:
                page_cache.popitem(last=False)
        return Response(png, media_type="image/png", headers=headers)

    return ingest
