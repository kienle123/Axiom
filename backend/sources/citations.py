"""Conservative local bibliography indexing. No metadata guesses or external lookups."""

import json
import re
from urllib.parse import quote

from fastapi import HTTPException

from ..core.models import StrictModel
from ..core.parsing import normalize
from ..core.store import dump, now, revision, uid
from .cross_paper import discover_cross_paper_links, propose_cross_paper_links

PARSER_VERSION = "bibliography-v2"
MARKER = re.compile(r"(?m)^\s*(?:\[(\d{1,4}|[A-Za-z][A-Za-z0-9+.:_-]{1,20})\]|(\d{1,4})\.)\s+")
YEAR = re.compile(r"\b(?:18|19|20)\d{2}\b")
SECTION = re.compile(
    r"^(?:Methods|Acknowledg\w*|Supplementary\s+(?:Information|Material)|Extended Data)\s*$", re.I
)


def identifiers(text):
    doi = re.search(r"\b10\.\d{4,9}/[^\s<>\"\]]+", text, re.I)
    doi = doi.group(0).rstrip(".,;") if doi else None
    if doi and doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    arxiv = re.search(
        r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
        text,
        re.I,
    )
    arxiv = arxiv.group(1) if arxiv else None
    url = re.search(r"https?://[^\s<>\"]+", text)
    url = url.group(0).rstrip(".,;)") if url else None
    if doi:
        url = "https://doi.org/" + quote(doi, safe="/():;")
    elif arxiv:
        url = "https://arxiv.org/abs/" + arxiv
    return doi, arxiv, url


def parse_references(blocks):
    """Numbered entries with a year or explicit identifier; retain duplicate labels."""
    output = []
    current = None
    max_page = max((b["page"] for b in blocks), default=1)
    references_section = False

    def finish():
        nonlocal current
        if current:
            raw = normalize(" ".join(fragment["quote"] for fragment in current["anchors"]))
            doi, arxiv, url = identifiers(raw)
            if len(raw) > 30 and (YEAR.search(raw) or doi or arxiv):
                output.append(
                    {
                        "label": current["label"],
                        "raw_text": raw,
                        "anchors": current["anchors"],
                        "doi": doi,
                        "arxiv": arxiv,
                        "url": url,
                    }
                )
        current = None

    for block in blocks:
        raw = block.get("raw_text") or block["text"]
        if re.search(r"(?im)^\s*(?:references|bibliography)\s*$", raw):
            references_section = True
        if SECTION.fullmatch(raw.strip()):
            finish()
            references_section = False
            continue
        matches = list(MARKER.finditer(raw))
        matches = [
            m
            for m in matches
            if (m.group(1) and m.group(1).isdigit()) or references_section or block["page"] >= max_page * 0.6
        ]
        if matches:
            prefix = raw[: matches[0].start()].strip()
            if current and len(prefix) > 8:
                current["anchors"].append({"passage_id": block["id"], "quote": normalize(prefix)})
            for index, match in enumerate(matches):
                finish()
                text = raw[
                    match.start() : matches[index + 1].start() if index + 1 < len(matches) else len(raw)
                ].strip()
                raw_label = match.group(1) or match.group(2)
                current = {
                    "label": str(int(raw_label)) if raw_label.isdigit() else raw_label,
                    "anchors": [{"passage_id": block["id"], "quote": normalize(text)}],
                }
        elif current and len(raw.strip()) > 8:
            current["anchors"].append({"passage_id": block["id"], "quote": normalize(raw)})
    finish()
    return output


def index_document(db, document_id):
    existing = db.execute("SELECT 1 FROM citation_indexes WHERE document_id=?", (document_id,)).fetchone()
    if existing:
        return
    doc = db.execute("SELECT metadata FROM documents WHERE id=?", (document_id,)).fetchone()
    passages = [
        dict(p)
        for p in db.execute("SELECT * FROM passages WHERE document_id=? ORDER BY page,rowid", (document_id,))
    ]
    known = {p["id"]: p for p in passages}
    raw = json.loads(doc["metadata"]).get("raw_blocks", passages)
    blocks = [
        {**known[p["id"]], "raw_text": p.get("raw_text", p.get("text", ""))} for p in raw if p["id"] in known
    ]
    for entry in parse_references(blocks):
        # Keep only source fragments that still match stored parsed text.
        anchors = [
            a for a in entry["anchors"] if normalize(a["quote"]) in normalize(known[a["passage_id"]]["text"])
        ]
        if not anchors or len(anchors) != len(entry["anchors"]):
            continue
        db.execute(
            "INSERT INTO citations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                uid(),
                document_id,
                entry["label"],
                entry["raw_text"],
                dump(anchors),
                entry["doi"],
                entry["arxiv"],
                entry["url"],
                None,
                1,
                now(),
            ),
        )
    db.execute("INSERT INTO citation_indexes VALUES (?,?,?)", (document_id, PARSER_VERSION, now()))


class CitationLink(StrictModel):
    linked_document_id: str | None
    expected_version: int


def register_citations(app, store):
    # Existing documents are indexed once, without changing scientific records.
    with store.connect() as db:
        for row in db.execute(
            "SELECT id FROM documents WHERE id NOT IN (SELECT document_id FROM citation_indexes)"
        ).fetchall():
            index_document(db, row["id"])

    @app.get("/api/documents/{document_id}/citations")
    def citations(document_id: str):
        with store.connect() as db:
            if not db.execute("SELECT id FROM documents WHERE id=?", (document_id,)).fetchone():
                raise HTTPException(404, "Paper not found")
            passage_pages = {
                row["id"]: row["page"]
                for row in db.execute("SELECT id, page FROM passages WHERE document_id=?", (document_id,))
            }
            rows = []
            for row in db.execute(
                "SELECT * FROM citations WHERE document_id=? ORDER BY CASE WHEN label GLOB '[0-9]*' THEN 0 ELSE 1 END, CAST(label AS INTEGER), label, created_at",
                (document_id,),
            ):
                entry = dict(row)
                entry["anchors"] = json.loads(row["anchors"])
                entry["pages"] = [passage_pages[a["passage_id"]] for a in entry["anchors"]]
                rows.append(entry)
            return rows

    @app.patch("/api/citations/{citation_id}")
    def link_citation(citation_id: str, body: CitationLink):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM citations WHERE id=?", (citation_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Citation not found")
            if row["version"] != body.expected_version:
                raise HTTPException(409, "Citation changed; refresh before saving")
            if (
                body.linked_document_id
                and not db.execute(
                    "SELECT id FROM documents WHERE id=?", (body.linked_document_id,)
                ).fetchone()
            ):
                raise HTTPException(404, "Linked paper not found")
            db.execute(
                "UPDATE citations SET linked_document_id=?,version=version+1 WHERE id=?",
                (body.linked_document_id, citation_id),
            )
            revision(
                db,
                citation_id,
                "link_citation",
                row["version"] + 1,
                dict(row),
                {**dict(row), "linked_document_id": body.linked_document_id, "version": row["version"] + 1},
                "User-selected paper match; no automatic bibliographic identity inferred",
            )
            return {"id": citation_id, "version": row["version"] + 1}

    @app.get("/api/documents/{document_id}/cross-paper-links")
    def cross_paper_links(document_id: str):
        with store.connect() as db:
            if not db.execute("SELECT id FROM documents WHERE id=?", (document_id,)).fetchone():
                raise HTTPException(404, "Paper not found")
            return discover_cross_paper_links(db, document_id)

    @app.post("/api/documents/{document_id}/cross-paper-links")
    def propose_cross_paper(document_id: str):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT id FROM documents WHERE id=?", (document_id,)).fetchone():
                raise HTTPException(404, "Paper not found")
            return propose_cross_paper_links(db, document_id)
