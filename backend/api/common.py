"""Shared database lookup and anchor/edge validation helpers for API routes."""

import json

from fastapi import HTTPException

from ..core.models import Knowledge, validate_relationship_roles
from ..core.parsing import normalize
from ..core.store import validated_table


def require(db, table: str, entity: str) -> dict:
    table_name = validated_table(table)
    row = db.execute(f"SELECT * FROM {table_name} WHERE id=?", (entity,)).fetchone()  # noqa: S608
    if row is None:
        raise HTTPException(404, "Record not found")
    return dict(row)


def check_anchors(db, knowledge: Knowledge, document_id: str | None) -> None:
    for anchor in knowledge.anchors:
        passage = db.execute("SELECT * FROM passages WHERE id=?", (anchor.passage_id,)).fetchone()
        if not passage or (document_id and passage["document_id"] != document_id):
            raise HTTPException(422, "Source anchor must reference a passage in this document")
        if normalize(anchor.quote) not in normalize(passage["text"]):
            raise HTTPException(422, "Source quote is absent from cited passage")


def check_edge(db, source: str, target: str, relation: str) -> None:
    a = json.loads(require(db, "nodes", source)["payload"])
    b = json.loads(require(db, "nodes", target)["payload"])
    try:
        validate_relationship_roles(a["type"], b["type"], relation)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
