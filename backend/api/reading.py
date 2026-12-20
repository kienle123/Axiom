"""W-03 Reading UX routes: M1 resume state, M2 memory cards/notes, and R1 3-axis review."""

import json

from fastapi import HTTPException
from pydantic import Field

from ..core.models import (
    ExtractionAccuracy,
    PaperNotePayload,
    PaperReadingStatePayload,
    PersonalUnderstanding,
    ScientificAssessment,
    StrictModel,
)
from ..core.store import dump, now, uid
from ..workspace.graph_editing import (
    customization,
    node_record,
    resolve_reading_review,
    save_customization,
)
from .common import require


class ReadingStateUpdate(StrictModel):
    state: PaperReadingStatePayload
    expected_version: int | None = Field(default=None, ge=0)


class PaperNoteUpdate(StrictModel):
    payload: PaperNotePayload
    expected_version: int | None = Field(default=None, ge=0)


class SelectionNoteCreate(StrictModel):
    payload: PaperNotePayload
    entity_id: str | None = Field(default=None, max_length=200)


class ReadingReviewPatch(StrictModel):
    extraction_accuracy: ExtractionAccuracy | None = None
    scientific_assessment: ScientificAssessment | None = None
    personal_understanding: PersonalUnderstanding | None = None
    expected_graph_version: int | None = Field(default=None, ge=0)


def _format_note_row(row) -> dict:
    return {
        "id": row["id"],
        "document_id": row["document_id"],
        "entity_id": row["entity_id"],
        "kind": row["kind"],
        "payload": json.loads(row["payload"]),
        "version": row["version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _format_reading_state_row(document_id: str, row) -> dict:
    if row is None:
        return {
            "document_id": document_id,
            "state": PaperReadingStatePayload().model_dump(mode="json"),
            "version": 0,
            "updated_at": None,
            "has_saved_state": False,
        }
    return {
        "document_id": row["document_id"],
        "state": PaperReadingStatePayload.model_validate(json.loads(row["payload"])).model_dump(mode="json"),
        "version": row["version"],
        "updated_at": row["updated_at"],
        "has_saved_state": True,
    }


def register_reading(app, store) -> None:
    """Register per-paper reading state (M1), memory cards/notes (M2), and 3-axis review (R1)."""

    @app.get("/api/documents/{document_id}/reading-state")
    def get_reading_state(document_id: str):
        with store.connect() as db:
            require(db, "documents", document_id)
            row = db.execute(
                "SELECT * FROM paper_reading_state WHERE document_id=?", (document_id,)
            ).fetchone()
            return _format_reading_state_row(document_id, row)

    @app.put("/api/documents/{document_id}/reading-state")
    def put_reading_state(document_id: str, body: ReadingStateUpdate):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "documents", document_id)
            existing = db.execute(
                "SELECT * FROM paper_reading_state WHERE document_id=?", (document_id,)
            ).fetchone()
            current_version = existing["version"] if existing else 0
            if body.expected_version is not None and body.expected_version != current_version:
                raise HTTPException(409, "Reading state changed in another window. Refresh and try again.")
            next_version = current_version + 1
            stamp = now()
            payload_json = dump(body.state.model_dump(mode="json"))
            db.execute(
                """INSERT INTO paper_reading_state (document_id, payload, version, updated_at)
                VALUES (?,?,?,?)
                ON CONFLICT(document_id) DO UPDATE SET
                 payload=excluded.payload,
                 version=excluded.version,
                 updated_at=excluded.updated_at""",
                (document_id, payload_json, next_version, stamp),
            )
            saved = db.execute(
                "SELECT * FROM paper_reading_state WHERE document_id=?", (document_id,)
            ).fetchone()
            return _format_reading_state_row(document_id, saved)

    @app.get("/api/documents/{document_id}/notes")
    def get_notes(document_id: str):
        with store.connect() as db:
            require(db, "documents", document_id)
            rows = db.execute(
                "SELECT * FROM paper_notes WHERE document_id=? AND archived=0 ORDER BY updated_at DESC, rowid DESC",
                (document_id,),
            ).fetchall()
            paper_card = None
            node_takeaways: dict[str, dict] = {}
            selection_notes: list[dict] = []
            for row in rows:
                formatted = _format_note_row(row)
                if row["kind"] == "paper_card" and row["entity_id"] is None and paper_card is None:
                    paper_card = formatted
                elif row["kind"] == "node_takeaway" and row["entity_id"]:
                    node_takeaways[row["entity_id"]] = formatted
                elif row["kind"] == "selection_note":
                    selection_notes.append(formatted)
            return {
                "document_id": document_id,
                "paper_card": paper_card,
                "node_takeaways": node_takeaways,
                "selection_notes": selection_notes,
            }

    @app.put("/api/documents/{document_id}/notes/paper-card")
    def put_paper_card(document_id: str, body: PaperNoteUpdate):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "documents", document_id)
            existing = db.execute(
                """SELECT * FROM paper_notes
                WHERE document_id=? AND kind='paper_card' AND entity_id IS NULL AND archived=0""",
                (document_id,),
            ).fetchone()
            current_version = existing["version"] if existing else 0
            if body.expected_version is not None and body.expected_version != current_version:
                raise HTTPException(409, "Paper memory card changed. Refresh before saving.")
            stamp = now()
            payload_json = dump(body.payload.model_dump(mode="json"))
            if existing is None:
                note_id = uid()
                db.execute(
                    """INSERT INTO paper_notes
                    (id, document_id, entity_id, kind, payload, archived, version, created_at, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (note_id, document_id, None, "paper_card", payload_json, 0, 1, stamp, stamp),
                )
            else:
                note_id = existing["id"]
                db.execute(
                    "UPDATE paper_notes SET payload=?, version=?, updated_at=? WHERE id=?",
                    (payload_json, current_version + 1, stamp, note_id),
                )
            saved = db.execute("SELECT * FROM paper_notes WHERE id=?", (note_id,)).fetchone()
            return _format_note_row(saved)

    @app.put("/api/documents/{document_id}/notes/nodes/{entity_id}")
    def put_node_takeaway(document_id: str, entity_id: str, body: PaperNoteUpdate):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "documents", document_id)
            existing = db.execute(
                """SELECT * FROM paper_notes
                WHERE document_id=? AND entity_id=? AND kind='node_takeaway' AND archived=0""",
                (document_id, entity_id),
            ).fetchone()
            current_version = existing["version"] if existing else 0
            if body.expected_version is not None and body.expected_version != current_version:
                raise HTTPException(409, "Node takeaway changed. Refresh before saving.")
            stamp = now()
            payload_json = dump(body.payload.model_dump(mode="json"))
            if existing is None:
                note_id = uid()
                db.execute(
                    """INSERT INTO paper_notes
                    (id, document_id, entity_id, kind, payload, archived, version, created_at, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (note_id, document_id, entity_id, "node_takeaway", payload_json, 0, 1, stamp, stamp),
                )
            else:
                note_id = existing["id"]
                db.execute(
                    "UPDATE paper_notes SET payload=?, version=?, updated_at=? WHERE id=?",
                    (payload_json, current_version + 1, stamp, note_id),
                )
            saved = db.execute("SELECT * FROM paper_notes WHERE id=?", (note_id,)).fetchone()
            return _format_note_row(saved)

    @app.post("/api/documents/{document_id}/notes/selections", status_code=201)
    def create_selection_note(document_id: str, body: SelectionNoteCreate):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "documents", document_id)
            note_id = uid()
            stamp = now()
            db.execute(
                """INSERT INTO paper_notes
                (id, document_id, entity_id, kind, payload, archived, version, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    note_id,
                    document_id,
                    body.entity_id,
                    "selection_note",
                    dump(body.payload.model_dump(mode="json")),
                    0,
                    1,
                    stamp,
                    stamp,
                ),
            )
            saved = db.execute("SELECT * FROM paper_notes WHERE id=?", (note_id,)).fetchone()
            return _format_note_row(saved)

    @app.delete("/api/documents/{document_id}/notes/{note_id}")
    def archive_note(document_id: str, note_id: str):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "documents", document_id)
            cursor = db.execute(
                """UPDATE paper_notes SET archived=1, version=version+1, updated_at=?
                WHERE id=? AND document_id=? AND archived=0""",
                (now(), note_id, document_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(404, "Note not found")
            return {"id": note_id, "archived": True}

    @app.patch("/api/nodes/{entity_id}/reading-review")
    def patch_reading_review(entity_id: str, body: ReadingReviewPatch):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            node = node_record(db, entity_id)
            if node["type"] == "source":
                raise HTTPException(422, "Source records do not carry reading review axes.")
            meta = customization(db, entity_id)
            expected = meta["version"] if body.expected_graph_version is None else body.expected_graph_version
            existing_override = meta["payload"].get("reading_review")
            merged = dict(existing_override) if isinstance(existing_override, dict) else {}
            patch_values = body.model_dump(exclude={"expected_graph_version"}, exclude_none=True)
            merged.update(patch_values)
            next_version = save_customization(
                db,
                entity_id,
                "node",
                node["document_id"],
                expected,
                payload={"reading_review": merged},
                action="update_reading_review",
            )
            updated_meta = customization(db, entity_id)
            return {
                "id": entity_id,
                "reading_review": resolve_reading_review(node, updated_meta),
                "graph_version": next_version,
            }
