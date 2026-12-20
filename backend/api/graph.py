"""Knowledge graph read, review, editing, revision history, and JSON export routes."""

import json
import sqlite3

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from ..core.models import (
    SCHEMA_VERSION,
    EdgeInput,
    Edit,
    Knowledge,
    ManualNode,
    NodeType,
    Review,
    validate_relationship_roles,
)
from ..core.store import ALL_TABLES, dump, now, revision, uid, validated_table
from ..workspace.graph_editing import (
    active,
    add_connection,
    apply_node_presentation,
    archived,
    format_edge_record,
    load_customizations,
    node_record,
    save_presentation,
)
from .common import check_anchors, check_edge, require


def register_graph(app, store) -> None:
    """Register knowledge graph query, proposal review, node/edge mutations, history, and export."""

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

    @app.get("/api/export")
    def export():
        with store.connect() as db:
            result = {
                "format": "axiom-knowledge-graph",
                "schema_version": SCHEMA_VERSION,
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
                "visualization_files_included": False,
                "note": "JSON includes text, source anchors, proposals, extraction artifacts, saved visualization specs, reading state, notes, and history. Back up the full data directory for PDF bytes, imported source-math snapshots, and saved visualization HTML files.",
            }
            return JSONResponse(
                result, headers={"Content-Disposition": 'attachment; filename="axiom-graph.json"'}
            )
