"""Paper graph editing and presentation, with recoverable deletion and history.

Presentation lives beside scientific payloads. Deletion hides stored records;
source passages, original extraction output and prior revisions are retained.
"""

import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from ..core.models import (
    EdgeInput,
    Evaluations,
    NodePresentation,
    StrictModel,
    map_evaluations_to_r1,
    validate_relationship_roles,
)
from ..core.store import dump, now, revision, uid


def customization(db, entity_id):
    row = db.execute("SELECT * FROM graph_customizations WHERE entity_id=?", (entity_id,)).fetchone()
    return (
        {**dict(row), "payload": json.loads(row["payload"])}
        if row
        else {"entity_id": entity_id, "payload": {}, "archived": 0, "version": 0}
    )


def load_customizations(db, document_id: str | None = None) -> dict[str, dict]:
    if document_id is not None:
        rows = db.execute(
            "SELECT * FROM graph_customizations WHERE document_id=? OR document_id IS NULL",
            (document_id,),
        )
    else:
        rows = db.execute("SELECT * FROM graph_customizations")
    return {row["entity_id"]: {**dict(row), "payload": json.loads(row["payload"])} for row in rows}


def archived(db, entity_id):
    return bool(customization(db, entity_id)["archived"])


def active(db, entity_id):
    if archived(db, entity_id):
        raise HTTPException(
            409, "This item is deleted. Restore it from Deleted items before editing or reviewing."
        )


def node_record(db, identity, include_deleted=False):
    row = db.execute("SELECT * FROM nodes WHERE id=?", (identity,)).fetchone()
    pending = row is None
    if pending:
        row = db.execute(
            "SELECT * FROM proposals WHERE id=? AND kind='node' AND status='pending'", (identity,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Node is no longer available. Refresh the graph.")
    if not include_deleted:
        active(db, identity)
    return {**dict(row), **json.loads(row["payload"]), "candidate": pending}


_VALID_EXTRACTION_ACCURACY = frozenset({"proposed", "confirmed", "corrected", "rejected"})
_VALID_SCIENTIFIC_ASSESSMENT = frozenset({"unassessed", "supported", "questionable", "disputed"})
_VALID_PERSONAL_UNDERSTANDING = frozenset({"unfamiliar", "understood", "revisit"})


def resolve_reading_review(node: dict, meta: dict | None) -> dict[str, str]:
    """Compute R1 3-axis review state from legacy Evaluations plus stored reading_review overrides."""
    raw_evals = node.get("evaluations") or {}
    evaluations = Evaluations.model_validate(raw_evals) if isinstance(raw_evals, dict) else Evaluations()
    is_pending = bool(node.get("candidate"))
    version = int(node.get("version") or 1)
    base = map_evaluations_to_r1(
        evaluations,
        review_status="pending" if is_pending else "accepted",
        corrected=(not is_pending and version > 2),
    ).model_dump(mode="json")
    stored = (meta["payload"] if meta and isinstance(meta.get("payload"), dict) else {}).get("reading_review")
    if isinstance(stored, dict):
        if stored.get("extraction_accuracy") in _VALID_EXTRACTION_ACCURACY:
            base["extraction_accuracy"] = stored["extraction_accuracy"]
        if stored.get("scientific_assessment") in _VALID_SCIENTIFIC_ASSESSMENT:
            base["scientific_assessment"] = stored["scientific_assessment"]
        if stored.get("personal_understanding") in _VALID_PERSONAL_UNDERSTANDING:
            base["personal_understanding"] = stored["personal_understanding"]
    return base


def apply_node_presentation(node: dict, meta: dict | None) -> dict:
    payload = meta["payload"] if meta else {}
    result = {
        **node,
        "name": payload.get("name", ""),
        "summary": payload.get("summary", ""),
        "collapsed": payload.get("collapsed", False),
        "graph_version": meta["version"] if meta else 0,
    }
    if node.get("type") != "source":
        result["reading_review"] = resolve_reading_review(node, meta)
    return result


def node_presentation(db, node):
    return apply_node_presentation(node, customization(db, node["id"]))


def format_edge_record(
    row: dict,
    *,
    pending: bool,
    meta: dict | None,
    origin_proposal: dict | None,
    document_id: str | None,
) -> dict:
    item = {**dict(row), **(json.loads(row["payload"]) if pending else {}), "candidate": pending}
    meta_payload = meta["payload"] if meta else {}
    evidence = json.loads(origin_proposal["payload"]) if origin_proposal else (item if pending else {})
    item["anchors"] = meta_payload.get("anchors", evidence.get("anchors", []))
    item["premise_group"] = meta_payload.get("premise_group", evidence.get("premise_group"))
    item["human_authored"] = meta_payload.get(
        "human_authored",
        evidence.get("human_authored", not pending and not origin_proposal),
    )
    raw_origin = meta_payload.get("origin") or evidence.get("origin")
    if not raw_origin:
        rationale_text = str(item.get("rationale") or "")
        if item["human_authored"]:
            raw_origin = "user"
        elif rationale_text.startswith("Suggested by offline scattered-support retrieval"):
            raw_origin = "scattered_support"
        elif rationale_text.startswith("Inferred named-result dependency:"):
            raw_origin = "extraction_inferred"
        elif rationale_text.startswith("Cites ["):
            raw_origin = "cross_paper"
        else:
            raw_origin = "extraction"
    item["origin"] = raw_origin
    item["inferred"] = bool(
        meta_payload.get(
            "inferred",
            evidence.get(
                "inferred", raw_origin in ("scattered_support", "extraction_inferred", "cross_paper")
            ),
        )
    )
    item["version"] = (
        row["version"]
        if pending
        else max(origin_proposal["version"] if origin_proposal else 1, meta_payload.get("edge_version", 1))
    )
    item["graph_version"] = meta["version"] if meta else 0
    item["document_id"] = document_id
    item["payload"] = None
    return item


def edge_record(db, identity, include_deleted=False):
    row = db.execute("SELECT * FROM edges WHERE id=?", (identity,)).fetchone()
    pending = row is None
    if pending:
        row = db.execute(
            "SELECT * FROM proposals WHERE id=? AND kind='edge' AND status='pending'", (identity,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Link is no longer available. Refresh the graph.")
    item = {**dict(row), **(json.loads(row["payload"]) if pending else {}), "candidate": pending}
    if not include_deleted:
        active(db, identity)
        active(db, item["source"])
        active(db, item["target"])
    meta = customization(db, identity)
    proposal = (
        db.execute("SELECT payload,version FROM proposals WHERE id=?", (row["proposal_id"],)).fetchone()
        if not pending and row["proposal_id"]
        else None
    )
    return format_edge_record(
        dict(row),
        pending=pending,
        meta=meta,
        origin_proposal=dict(proposal) if proposal else None,
        document_id=node_record(db, item["source"], True)["document_id"],
    )


def save_customization(
    db,
    identity,
    kind,
    document_id,
    expected,
    *,
    payload=None,
    deleted=None,
    action="edit_graph_presentation",
    record=True,
):
    before = customization(db, identity)
    if before["version"] != expected:
        raise HTTPException(409, "Graph display or deletion state changed. Refresh before saving.")
    data = {**before["payload"], **(payload or {})}
    hidden = before["archived"] if deleted is None else int(deleted)
    if data == before["payload"] and hidden == before["archived"]:
        return before["version"]
    version = before["version"] + 1
    stamp = now()
    db.execute(
        """INSERT INTO graph_customizations VALUES (?,?,?,?,?,?,?,?)
        ON CONFLICT(entity_id) DO UPDATE SET payload=excluded.payload,archived=excluded.archived,
        version=excluded.version,updated_at=excluded.updated_at""",
        (identity, kind, document_id, dump(data), hidden, version, stamp, stamp),
    )
    if record:
        revision(
            db,
            identity,
            action,
            version,
            {
                "graph_version": before["version"],
                "presentation": before["payload"],
                "deleted": bool(before["archived"]),
            },
            {"graph_version": version, "presentation": data, "deleted": bool(hidden)},
            "Graph display/deletion state; scientific payload and original source are retained",
        )
    return version


def save_presentation(db, node, body: NodePresentation):
    if node["type"] == "source":
        raise HTTPException(422, "Source records use the paper title. Select a scientific node.")
    payload = {
        key: value.strip() if isinstance(value, str) else value
        for key, value in body.model_dump(exclude={"expected_graph_version"}, exclude_none=True).items()
    }
    return save_customization(
        db, node["id"], "node", node["document_id"], body.expected_graph_version, payload=payload
    )


def check_connection(db, source, target, relation):
    if source == target:
        raise HTTPException(422, "Choose two different nodes.")
    a, b = node_record(db, source), node_record(db, target)
    if relation == "reported_in":
        raise HTTPException(422, "Source provenance is managed automatically.")
    if a["document_id"] != b["document_id"]:
        raise HTTPException(
            422, "Choose two nodes from the same paper. Use the project map for cross-paper connections."
        )
    try:
        validate_relationship_roles(a["type"], b["type"], relation)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return a, b


def check_duplicate(db, source, target, relation, exclude=None):
    matches = [
        dict(r)
        for r in db.execute(
            "SELECT id FROM edges WHERE source=? AND target=? AND type=?", (source, target, relation)
        )
    ]
    for row in db.execute("SELECT id,payload FROM proposals WHERE kind='edge' AND status='pending'"):
        data = json.loads(row["payload"])
        if (data["source"], data["target"], data["type"]) == (source, target, relation):
            matches.append(dict(row))
    for match in matches:
        if match["id"] != exclude:
            message = (
                "A matching link is in Deleted items. Restore it there."
                if archived(db, match["id"])
                else "This relationship already exists. Select it to edit."
            )
            raise HTTPException(409, message)


def incident_edges(db, node_id):
    result = [
        dict(row) for row in db.execute("SELECT * FROM edges WHERE source=? OR target=?", (node_id, node_id))
    ]
    for row in db.execute("SELECT id,payload FROM proposals WHERE kind='edge' AND status='pending'"):
        data = json.loads(row["payload"])
        if node_id in (data["source"], data["target"]):
            result.append({"id": row["id"], **data})
    return result


def add_connection(db, body):
    a, b = check_connection(db, body.source, body.target, body.type.value)
    check_duplicate(db, body.source, body.target, body.type.value)
    entity = uid()
    payload = {**body.model_dump(mode="json"), "anchors": [], "human_authored": True}
    pending = a["candidate"] or b["candidate"]
    if pending:
        owner = a if a["candidate"] else b
        db.execute(
            "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?)",
            (entity, a["document_id"], owner["run_id"], "edge", dump(payload), "pending", 1, now()),
        )
    else:
        db.execute(
            "INSERT INTO edges VALUES (?,?,?,?,?,?,?)",
            (entity, body.source, body.target, body.type.value, body.rationale, None, now()),
        )
        if body.premise_group is not None:
            save_customization(
                db,
                entity,
                "edge",
                a["document_id"],
                0,
                payload={"premise_group": body.premise_group.model_dump(mode="json")},
                record=False,
            )
    revision(
        db,
        entity,
        "create_edge_proposal" if pending else "create_edge",
        1,
        None,
        payload,
        "Human-created relationship; pending endpoints remain unreviewed. Associated run is the endpoint's origin, not a new model output.",
    )
    return {"id": entity, "candidate": pending}


class EditConnection(EdgeInput):
    expected_version: int = Field(ge=1)
    expected_graph_version: int = Field(default=0, ge=0)


class GraphMutation(StrictModel):
    expected_version: int = Field(ge=1)
    expected_graph_version: int = Field(default=0, ge=0)


class CollapseItem(StrictModel):
    id: str
    expected_graph_version: int = Field(ge=0)


class CollapseBatch(StrictModel):
    nodes: list[CollapseItem] = Field(min_length=1, max_length=2000)
    collapsed: bool


def register_graph_editing(app, store):
    @app.patch("/api/graph/nodes/{node_id}/presentation")
    def presentation(node_id: str, body: NodePresentation):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            version = save_presentation(db, node_record(db, node_id), body)
        return {"id": node_id, "graph_version": version}

    @app.patch("/api/graph/presentation")
    def collapse(body: CollapseBatch):
        if len({item.id for item in body.nodes}) != len(body.nodes):
            raise HTTPException(422, "A node may appear only once.")
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for item in body.nodes:
                save_presentation(
                    db,
                    node_record(db, item.id),
                    NodePresentation(
                        expected_graph_version=item.expected_graph_version, collapsed=body.collapsed
                    ),
                )
        return {"updated": len(body.nodes)}

    @app.patch("/api/edges/{edge_id}")
    def edit_edge(edge_id: str, body: EditConnection):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            before = edge_record(db, edge_id)
            if before["type"] == "reported_in":
                raise HTTPException(422, "Source provenance is managed automatically.")
            if before["version"] != body.expected_version:
                raise HTTPException(409, "This link changed. Refresh before saving.")
            a, b = check_connection(db, body.source, body.target, body.type.value)
            if a["document_id"] != before["document_id"]:
                raise HTTPException(422, "A link cannot be moved into another paper.")
            if not before["candidate"] and (a["candidate"] or b["candidate"]):
                raise HTTPException(
                    422, "A reviewed link needs reviewed endpoints. Create a pending link instead."
                )
            check_duplicate(db, body.source, body.target, body.type.value, edge_id)
            changed = (before["source"], before["target"], before["type"]) != (
                body.source,
                body.target,
                body.type.value,
            )
            anchors = [] if changed else before["anchors"]
            premise_group = (
                body.premise_group.model_dump(mode="json")
                if body.premise_group is not None
                else (None if changed else before.get("premise_group"))
            )
            version = before["version"] + 1
            meta_version = save_customization(
                db,
                edge_id,
                "edge",
                a["document_id"],
                body.expected_graph_version,
                payload={
                    "edge_version": version,
                    "human_authored": True,
                    "anchors": anchors,
                    "premise_group": premise_group,
                },
                record=False,
            )
            after = {
                "source": body.source,
                "target": body.target,
                "type": body.type.value,
                "rationale": body.rationale,
                "anchors": anchors,
                "premise_group": premise_group,
                "human_authored": True,
            }
            if before["candidate"]:
                db.execute(
                    "UPDATE proposals SET payload=?,version=? WHERE id=?", (dump(after), version, edge_id)
                )
            else:
                db.execute(
                    "UPDATE edges SET source=?,target=?,type=?,rationale=? WHERE id=?",
                    (body.source, body.target, body.type.value, body.rationale, edge_id),
                )
            revision(
                db,
                edge_id,
                "edit_edge",
                version,
                before,
                after,
                "User-corrected relationship. Original evidence remains in history; retargeted links do not inherit its support.",
            )
        return {"id": edge_id, "version": version, "graph_version": meta_version}

    def delete_or_restore(kind, identity, body, deleted):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            item = node_record(db, identity, True) if kind == "node" else edge_record(db, identity, True)
            if item["type"] in ("source", "reported_in"):
                raise HTTPException(
                    422, "Imported source records and provenance links are retained automatically."
                )
            if item["version"] != body.expected_version:
                raise HTTPException(409, "This item changed. Refresh before continuing.")
            if not deleted and kind == "edge":
                check_connection(db, item["source"], item["target"], item["type"])
                check_duplicate(db, item["source"], item["target"], item["type"], identity)
            if not deleted and kind == "node":
                for link in incident_edges(db, identity):
                    other_id = link["target"] if link["source"] == identity else link["source"]
                    if archived(db, link["id"]) or archived(db, other_id):
                        continue
                    other = node_record(db, other_id)
                    a, b = (
                        (item["type"], other["type"])
                        if link["source"] == identity
                        else (other["type"], item["type"])
                    )
                    try:
                        validate_relationship_roles(a, b, link["type"])
                    except ValueError as exc:
                        raise HTTPException(
                            422,
                            f"A connected node changed type. Adjust it before restoring this {link['type']} link: {exc}",
                        ) from exc
            version = save_customization(
                db,
                identity,
                kind,
                item["document_id"],
                body.expected_graph_version,
                deleted=deleted,
                action=("delete_graph_" if deleted else "restore_graph_") + kind,
            )
        return {"id": identity, "graph_version": version, "deleted": deleted}

    @app.delete("/api/graph/nodes/{identity}")
    def delete_node(identity: str, body: GraphMutation):
        return delete_or_restore("node", identity, body, True)

    @app.delete("/api/graph/edges/{identity}")
    def delete_edge(identity: str, body: GraphMutation):
        return delete_or_restore("edge", identity, body, True)

    @app.post("/api/graph/deleted/{kind}/{identity}/restore")
    def restore(kind: Literal["node", "edge"], identity: str, body: GraphMutation):
        return delete_or_restore(kind, identity, body, False)

    @app.get("/api/graph/deleted")
    def deleted_items(document_id: str | None = None):
        result = []
        with store.connect() as db:
            for row in db.execute(
                "SELECT * FROM graph_customizations WHERE archived=1 ORDER BY updated_at DESC"
            ):
                if document_id and row["document_id"] != document_id:
                    continue
                item = (
                    node_record(db, row["entity_id"], True)
                    if row["kind"] == "node"
                    else edge_record(db, row["entity_id"], True)
                )
                data = json.loads(row["payload"])
                blocked = [
                    key for key in (item.get("source"), item.get("target")) if key and archived(db, key)
                ]
                label = data.get("name") or item.get("statement")
                if not label:
                    a, b = node_record(db, item["source"], True), node_record(db, item["target"], True)
                    label = f"{node_presentation(db, a)['name'] or a['statement'][:70]} → {item['type'].replace('_', ' ')} → {node_presentation(db, b)['name'] or b['statement'][:70]}"
                result.append(
                    {
                        "id": row["entity_id"],
                        "kind": row["kind"],
                        "document_id": row["document_id"],
                        "name": label,
                        "version": item["version"],
                        "graph_version": row["version"],
                        "deleted_at": row["updated_at"],
                        "blocked_by": blocked,
                    }
                )
        return result
