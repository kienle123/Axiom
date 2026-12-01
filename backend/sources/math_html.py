"""Version-matched source math: explicit import once, reusable entirely offline."""

import copy
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path

import httpx
import pymupdf
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..core.models import Extraction
from ..core.store import dump, revision
from .math_parser import LABEL, VERSION, parse_source

ARXIV = re.compile(r"\b(?:arXiv:\s*)?((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})v[1-9]\d*)\b", re.I)
MAX_BYTES = 8 * 1024 * 1024


def detect_id(path):
    with pymupdf.open(path) as pdf:
        text = " ".join(pdf[i].get_text() for i in range(min(2, len(pdf))))
    ids = set(ARXIV.findall(text))
    return next(iter(ids)) if len(ids) == 1 else None


def source_dir(store, document_id):
    return store.root / "math-sources" / document_id


def load_source(store, document_id):
    pointer = source_dir(store, document_id) / "current.json"
    if not pointer.exists():
        return None
    try:
        pointer_data = json.loads(pointer.read_text())
        digest = pointer_data["sha256"]
        if not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("Invalid source digest")
        index_bytes = (pointer.parent / (digest + ".json")).read_bytes()
        if (
            pointer_data.get("index_sha256")
            and hashlib.sha256(index_bytes).hexdigest() != pointer_data["index_sha256"]
        ):
            raise ValueError("Source index checksum differs")
        data = json.loads(index_bytes)
        content = (pointer.parent / (digest + ".html")).read_bytes()
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("Source snapshot checksum differs")
        if data["version"] != VERSION or not pointer_data.get("index_sha256"):
            data = {**data, **parse_source(content.decode("utf8"), data["arxiv_id"])}
        with store.connect() as db:
            doc = db.execute("SELECT sha256 FROM documents WHERE id=?", (document_id,)).fetchone()
        if not doc or data["pdf_sha256"] != doc["sha256"]:
            raise ValueError("Source math does not match this PDF")
        if (
            hashlib.sha256((store.root / "documents" / f"{document_id}.pdf").read_bytes()).hexdigest()
            != doc["sha256"]
        ):
            raise ValueError("Stored PDF bytes changed")
        return data
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            "Stored source math is unavailable or damaged. Reimport the exact-version source; existing claims are preserved."
        ) from exc


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".source-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        Path(name).replace(path)
    finally:
        Path(name).unlink(missing_ok=True)


def download_source(arxiv_id):
    # A fixed official origin and exact version prevent arbitrary URL/SSRF requests.
    if not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})v[1-9]\d*", arxiv_id or "", re.I):
        raise ValueError("Invalid versioned arXiv identifier")
    url = "https://arxiv.org/html/" + arxiv_id
    try:
        with httpx.Client(trust_env=False, timeout=40, follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                if "text/html" not in response.headers.get("content-type", ""):
                    raise ValueError("arXiv did not return HTML source")
                parts = []
                size = 0
                for part in response.iter_bytes():
                    size += len(part)
                    if size > MAX_BYTES:
                        raise ValueError("Source HTML exceeds the 8 MiB limit")
                    parts.append(part)
                return b"".join(parts)
    except httpx.HTTPError as exc:
        raise ValueError(
            "Exact-version arXiv HTML is unavailable. No claim was changed; use the original PDF typesetting for this paper."
        ) from exc


def import_source(store, document_id, content=None):
    with store.connect() as db:
        doc = db.execute("SELECT sha256 FROM documents WHERE id=?", (document_id,)).fetchone()
    if not doc:
        raise ValueError("Paper not found")
    pdf_path = store.root / "documents" / f"{document_id}.pdf"
    if hashlib.sha256(pdf_path.read_bytes()).hexdigest() != doc["sha256"]:
        raise ValueError(
            "The stored PDF bytes changed. Reimport it as a new paper before matching source mathematics."
        )
    arxiv_id = detect_id(pdf_path)
    if not arxiv_id:
        raise ValueError(
            "No unique versioned arXiv ID was found in this PDF. Source math cannot be matched safely."
        )
    content = download_source(arxiv_id) if content is None else content
    if len(content) > MAX_BYTES:
        raise ValueError("Source HTML exceeds the 8 MiB limit")
    data = parse_source(content.decode("utf8"), arxiv_id)
    if not data["units"]:
        raise ValueError("This source has no supported labeled mathematical statements")
    digest = hashlib.sha256(content).hexdigest()
    data.update({"sha256": digest, "pdf_sha256": doc["sha256"], "url": "https://arxiv.org/html/" + arxiv_id})
    folder = source_dir(store, document_id)
    atomic(folder / (digest + ".html"), content)
    index = dump(data).encode()
    atomic(folder / (digest + ".json"), index)
    atomic(
        folder / "current.json",
        dump({"sha256": digest, "index_sha256": hashlib.sha256(index).hexdigest()}).encode(),
    )
    return data


def words(text):
    text = re.sub(r"(?<=\w)-\s+(?=\w)", "", text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    stop = {
        "the",
        "and",
        "for",
        "that",
        "with",
        "from",
        "this",
        "then",
        "there",
        "are",
        "can",
        "proof",
        "theorem",
        "lemma",
        "proposition",
        "corollary",
        "definition",
    }
    return {w for w in re.findall(r"[a-z]{3,}", text) if w not in stop}


def node_label(node):
    text = node["original_statement"] or node["statement"]
    match = LABEL.match(text)
    return match[1].lower() + ":" + match[2] if match else None


def enrich(nodes, edges, source, goal_labels=None):
    """Only unique numbered/goal matches with source-language overlap are eligible."""
    units = {}
    for unit in source["units"]:
        units.setdefault(unit["key"], []).append(unit)
    labels = {**(goal_labels or {}), **{n.get("key", n.get("id")): node_label(n) for n in nodes}}
    goals = {
        e.get("target_key", e.get("target")): labels.get(e.get("source_key", e.get("source")))
        for e in edges
        if e["type"] == "proved_by"
    }
    updated = []
    applied = []
    skipped = []
    for node in nodes:
        item = copy.deepcopy(node)
        key = node.get("key", node.get("id"))
        label = labels.get(key)
        if node["type"] == "proof":
            label = "proof:" + goals[key] if goals.get(key) else None
        candidates = units.get(label, []) if label else []
        reason = None
        if not label or not candidates:
            reason = "no_source_match"
        elif len(candidates) != 1:
            reason = "ambiguous_source_match"
        else:
            unit = candidates[0]
            if any(m["error"] for m in unit["math"]):
                reason = "unsupported_math_structure"
            elif len(unit["statement"]) > 12000:
                reason = "source_statement_too_long"
            else:
                evidence = node["original_statement"]
                if len(words(evidence)) < 4:
                    evidence = node["statement"][:1200]
                expected = words(evidence)
                overlap = len(expected & words(unit["prose"])) / max(1, len(expected))
                if len(expected) < 3 or overlap < 0.6:
                    reason = "source_text_mismatch"
                else:
                    item["statement"] = unit["statement"]
                    item["notes"] = (
                        node.get("notes", "")
                        + "\nSource math imported from "
                        + source["url"]
                        + "#"
                        + unit["id"]
                        + "; snapshot "
                        + source["sha256"]
                        + ". Original PDF text/anchors retained. Typography recovery is not proof validation."
                    )[-12000:]
                    applied.append(
                        {
                            "key": key,
                            "source_key": label,
                            "source_id": unit["id"],
                            "math_count": len(unit["math"]),
                            "word_overlap": round(overlap, 3),
                        }
                    )
        if reason:
            skipped.append({"key": key, "label": label, "reason": reason})
        updated.append(item)
    return updated, {
        "version": VERSION,
        "arxiv_id": source["arxiv_id"],
        "source_url": source["url"],
        "source_sha256": source["sha256"],
        "pdf_sha256": source["pdf_sha256"],
        "applied": applied,
        "skipped": skipped,
    }


def enrich_extraction(result, source):
    data = result.model_dump(mode="json")
    nodes, report = enrich(data["nodes"], data["edges"], source)
    return Extraction.model_validate({**data, "nodes": nodes}), report


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow_download: bool = False


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: str
    node_ids: list[str] = Field(min_length=1, max_length=1000)


def pending_plan(store, document_id, source):
    with store.connect() as db:
        rows = [
            dict(r)
            for r in db.execute(
                "SELECT p.* FROM proposals p LEFT JOIN graph_customizations g ON g.entity_id=p.id WHERE p.document_id=? AND p.status='pending' AND COALESCE(g.archived,0)=0",
                (document_id,),
            )
        ]
        goal_labels = {
            r["id"]: node_label(json.loads(r["payload"]))
            for r in db.execute("SELECT id,payload FROM nodes WHERE document_id=?", (document_id,))
        }
    nodes = []
    edges = []
    protected = []
    for row in rows:
        data = json.loads(row["payload"])
        if row["kind"] == "node":
            nodes.append({**data, "id": row["id"], "version": row["version"]})
            if row["version"] != 1 or "$" in data["statement"] or r"\(" in data["statement"]:
                protected.append(row["id"])
        else:
            edges.append(data)
    new, report = enrich(nodes, edges, source, goal_labels)
    protected = set(protected)
    by_id = {n["id"]: n for n in nodes}
    items = []
    for item in report["applied"]:
        key = item["key"]
        if key in protected:
            continue
        formatted = next(n for n in new if n["id"] == key)
        items.append(
            {
                "id": key,
                "version": by_id[key]["version"],
                "before": by_id[key]["statement"],
                "after": formatted["statement"],
                "math_count": item["math_count"],
                "knowledge": {k: v for k, v in formatted.items() if k not in ("id", "version")},
            }
        )
    return items, {
        **report,
        "applied": [p for p in report["applied"] if p["key"] not in protected],
        "skipped": [p for p in report["skipped"] if p["key"] not in protected],
        "protected_nodes": len(protected),
    }


def register_source_math(app, store):
    def require(document_id):
        with store.connect() as db:
            if not db.execute("SELECT id FROM documents WHERE id=?", (document_id,)).fetchone():
                raise HTTPException(404, "Paper not found")

    @app.get("/api/documents/{document_id}/source-math")
    def status(document_id: str):
        from .tex import tex_status

        require(document_id)
        try:
            source_error = None
            try:
                source = load_source(store, document_id)
            except ValueError as exc:
                source = None
                source_error = str(exc)
            arxiv_id = (
                source["arxiv_id"] if source else detect_id(store.root / "documents" / f"{document_id}.pdf")
            )
            plan, report = pending_plan(store, document_id, source) if source else ([], None)
            return {
                "arxiv_id": arxiv_id,
                "ready": bool(source),
                "source_error": source_error,
                "source": {k: source[k] for k in ("sha256", "url", "unit_count", "math_count")}
                if source
                else None,
                "plan": [{k: v for k, v in p.items() if k != "knowledge"} for p in plan],
                "report": report,
                "tex": tex_status(store, document_id),
                "notice": "Source import downloads public arXiv HTML once. Later extraction uses the saved snapshot offline. Edited and accepted claims are preserved.",
            }
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/documents/{document_id}/source-math")
    def fetch(document_id: str, body: DownloadRequest):
        require(document_id)
        if not body.allow_download:
            raise HTTPException(422, "Confirm the one-time arXiv source download")
        try:
            source = import_source(store, document_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ready": True, "sha256": source["sha256"], "units": source["unit_count"]}

    @app.post("/api/documents/{document_id}/source-tex")
    def fetch_tex(document_id: str, body: DownloadRequest):
        from .tex import import_tex

        require(document_id)
        if not body.allow_download:
            raise HTTPException(422, "Confirm the one-time arXiv TeX download")
        try:
            return import_tex(store, document_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/documents/{document_id}/source-math/apply")
    def apply(document_id: str, body: ApplyRequest):
        require(document_id)
        try:
            source = load_source(store, document_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not source or source["sha256"] != body.source_sha256:
            raise HTTPException(409, "Source snapshot changed; preview the formatting again")
        plan, report = pending_plan(store, document_id, source)
        by_id = {p["id"]: p for p in plan}
        if (
            not body.node_ids
            or len(body.node_ids) != len(set(body.node_ids))
            or not set(body.node_ids) <= set(by_id)
        ):
            raise HTTPException(409, "One or more claims changed; preview the formatting again")
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for key in body.node_ids:
                p = by_id[key]
                row = db.execute(
                    "SELECT * FROM proposals WHERE id=? AND status='pending' AND version=?",
                    (key, p["version"]),
                ).fetchone()
                if (
                    not row
                    or db.execute(
                        "SELECT 1 FROM graph_customizations WHERE entity_id=? AND archived=1", (key,)
                    ).fetchone()
                ):
                    raise HTTPException(409, "A claim changed; no formatting was saved")
                before = json.loads(row["payload"])
                after = p["knowledge"]
                if (
                    before["anchors"] != after["anchors"]
                    or before["original_statement"] != after["original_statement"]
                    or before["evaluations"] != after["evaluations"]
                ):
                    raise HTTPException(409, "Provenance immutability check failed; no formatting was saved")
                db.execute("UPDATE proposals SET payload=?,version=version+1 WHERE id=?", (dump(after), key))
                revision(
                    db,
                    key,
                    "edit_proposal",
                    row["version"] + 1,
                    before,
                    after,
                    "Restore mathematical typesetting from version-matched arXiv source "
                    + source["arxiv_id"],
                )
        return {"formatted": len(body.node_ids), "still_pending": True, "source_sha256": source["sha256"]}
