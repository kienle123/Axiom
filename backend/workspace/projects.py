"""Project organization and personal paper/idea maps, separate from scientific claims."""

import sqlite3

from fastapi import HTTPException
from pydantic import Field

from ..core.models import StrictModel
from ..core.store import now, revision, uid, validated_table


class ProjectInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)


class ProjectEdit(ProjectInput):
    expected_version: int


class IdeaInput(StrictModel):
    title: str = Field(min_length=1, max_length=1000)
    notes: str = Field(default="", max_length=12000)
    document_id: str | None = None


class IdeaEdit(IdeaInput):
    expected_version: int


class PositionInput(StrictModel):
    x: float = Field(ge=-100000, le=100000, allow_inf_nan=False)
    y: float = Field(ge=-100000, le=100000, allow_inf_nan=False)


class MapEdgeInput(StrictModel):
    source: str
    target: str
    label: str = Field(default="related to", min_length=1, max_length=80)
    notes: str = Field(default="", max_length=12000)


class MapEdgeEdit(StrictModel):
    expected_version: int
    label: str = Field(min_length=1, max_length=80)
    notes: str = Field(default="", max_length=12000)
    archived: bool = False


def register_projects(app, store):
    def require(db, table, identity):
        table_name = validated_table(table)
        row = db.execute(f"SELECT * FROM {table_name} WHERE id=?", (identity,)).fetchone()  # noqa: S608
        if not row:
            raise HTTPException(404, "Record not found")
        return dict(row)

    def member(db, project, document):
        if (
            document
            and not db.execute(
                "SELECT 1 FROM project_documents WHERE project_id=? AND document_id=?", (project, document)
            ).fetchone()
        ):
            raise HTTPException(422, "Add the linked paper to this project first")

    @app.get("/api/projects")
    def projects():
        with store.connect() as db:
            return [
                {
                    **dict(p),
                    "document_ids": [
                        r[0]
                        for r in db.execute(
                            "SELECT document_id FROM project_documents WHERE project_id=? ORDER BY added_at",
                            (p["id"],),
                        )
                    ],
                }
                for p in db.execute("SELECT * FROM projects ORDER BY created_at")
            ]

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectInput):
        if not body.name.strip():
            raise HTTPException(422, "Project name cannot be blank")
        with store.connect() as db:
            identity = uid()
            db.execute(
                "INSERT INTO projects VALUES (?,?,?,?,?,?)",
                (identity, body.name.strip(), body.description, 1, now(), now()),
            )
            revision(db, identity, "create_project", 1, None, body.model_dump())
            return require(db, "projects", identity)

    @app.patch("/api/projects/{project_id}")
    def edit_project(project_id: str, body: ProjectEdit):
        if not body.name.strip():
            raise HTTPException(422, "Project name cannot be blank")
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            before = require(db, "projects", project_id)
            if before["version"] != body.expected_version:
                raise HTTPException(409, "Project changed; refresh before saving")
            db.execute(
                "UPDATE projects SET name=?,description=?,version=version+1,updated_at=? WHERE id=?",
                (body.name.strip(), body.description, now(), project_id),
            )
            after = require(db, "projects", project_id)
            revision(db, project_id, "edit_project", after["version"], before, after)
            return after

    @app.put("/api/projects/{project_id}/papers/{document_id}")
    def add_paper(project_id: str, document_id: str):
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            require(db, "projects", project_id)
            doc = require(db, "documents", document_id)
            if db.execute(
                "SELECT 1 FROM project_documents WHERE project_id=? AND document_id=?",
                (project_id, document_id),
            ).fetchone():
                return {"added": False}
            db.execute("INSERT INTO project_documents VALUES (?,?,?)", (project_id, document_id, now()))
            node = db.execute(
                "SELECT * FROM overview_nodes WHERE project_id=? AND document_id=? AND kind='paper'",
                (project_id, document_id),
            ).fetchone()
            if node:
                db.execute(
                    "UPDATE overview_nodes SET archived=0,updated_at=? WHERE id=?", (now(), node["id"])
                )
            else:
                index = db.execute(
                    "SELECT count(*) FROM overview_nodes WHERE project_id=?", (project_id,)
                ).fetchone()[0]
                db.execute(
                    "INSERT INTO overview_nodes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        uid(),
                        project_id,
                        "paper",
                        document_id,
                        doc["title"],
                        "",
                        (index % 3) * 330,
                        (index // 3) * 250,
                        1,
                        0,
                        now(),
                        now(),
                    ),
                )
            revision(
                db,
                uid(),
                "add_project_paper",
                1,
                None,
                {"project_id": project_id, "document_id": document_id},
            )
            return {"added": True}

    @app.delete("/api/projects/{project_id}/papers/{document_id}")
    def remove_paper(project_id: str, document_id: str):
        with store.connect() as db:
            require(db, "projects", project_id)
            db.execute(
                "DELETE FROM project_documents WHERE project_id=? AND document_id=?",
                (project_id, document_id),
            )
            db.execute(
                "UPDATE overview_nodes SET archived=1,updated_at=? WHERE project_id=? AND document_id=? AND kind='paper'",
                (now(), project_id, document_id),
            )
            revision(
                db,
                uid(),
                "remove_project_paper",
                1,
                {"project_id": project_id, "document_id": document_id},
                {"paper_retained": True, "connections_retained": True},
            )
            return {"removed": True, "paper_retained": True}

    @app.get("/api/projects/{project_id}/overview")
    def overview(project_id: str):
        with store.connect() as db:
            project = require(db, "projects", project_id)
            nodes = [
                dict(n)
                for n in db.execute(
                    "SELECT * FROM overview_nodes WHERE project_id=? AND archived=0 ORDER BY created_at",
                    (project_id,),
                )
            ]
            ids = {n["id"] for n in nodes}
            edges = [
                dict(e)
                for e in db.execute(
                    "SELECT * FROM overview_edges WHERE project_id=? ORDER BY created_at", (project_id,)
                )
                if e["source"] in ids and e["target"] in ids
            ]
            return {"project": project, "nodes": nodes, "edges": edges}

    @app.post("/api/projects/{project_id}/ideas", status_code=201)
    def add_idea(project_id: str, body: IdeaInput):
        if not body.title.strip():
            raise HTTPException(422, "Idea title cannot be blank")
        with store.connect() as db:
            require(db, "projects", project_id)
            member(db, project_id, body.document_id)
            index = db.execute(
                "SELECT count(*) FROM overview_nodes WHERE project_id=?", (project_id,)
            ).fetchone()[0]
            identity = uid()
            db.execute(
                "INSERT INTO overview_nodes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    identity,
                    project_id,
                    "idea",
                    body.document_id,
                    body.title.strip(),
                    body.notes,
                    (index % 3) * 330,
                    (index // 3) * 250,
                    1,
                    0,
                    now(),
                    now(),
                ),
            )
            node = require(db, "overview_nodes", identity)
            revision(
                db,
                identity,
                "create_project_idea",
                1,
                None,
                node,
                "Personal research idea; not a validated scientific claim",
            )
            return node

    @app.patch("/api/overview/nodes/{node_id}")
    def edit_idea(node_id: str, body: IdeaEdit):
        if not body.title.strip():
            raise HTTPException(422, "Title cannot be blank")
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            before = require(db, "overview_nodes", node_id)
            if before["version"] != body.expected_version:
                raise HTTPException(409, "Card changed; refresh before saving")
            if before["kind"] == "paper" and body.document_id != before["document_id"]:
                raise HTTPException(422, "A paper card cannot be reassigned to another paper")
            if body.document_id != before["document_id"]:
                member(db, before["project_id"], body.document_id)
            db.execute(
                "UPDATE overview_nodes SET title=?,notes=?,document_id=?,version=version+1,updated_at=? WHERE id=?",
                (body.title.strip(), body.notes, body.document_id, now(), node_id),
            )
            after = require(db, "overview_nodes", node_id)
            revision(db, node_id, "edit_overview_card", after["version"], before, after)
            return after

    @app.put("/api/overview/nodes/{node_id}/position")
    def move_node(node_id: str, body: PositionInput):
        with store.connect() as db:
            require(db, "overview_nodes", node_id)
            db.execute(
                "UPDATE overview_nodes SET x=?,y=?,updated_at=? WHERE id=?", (body.x, body.y, now(), node_id)
            )
            return {"id": node_id, "x": body.x, "y": body.y}

    @app.post("/api/projects/{project_id}/connections", status_code=201)
    def add_connection(project_id: str, body: MapEdgeInput):
        if body.source == body.target or not body.label.strip():
            raise HTTPException(422, "Choose different cards and a connection label")
        with store.connect() as db:
            require(db, "projects", project_id)
            for identity in (body.source, body.target):
                node = require(db, "overview_nodes", identity)
                if node["project_id"] != project_id or node["archived"]:
                    raise HTTPException(422, "Both cards must be active in this project")
            identity = uid()
            try:
                db.execute(
                    "INSERT INTO overview_edges VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        identity,
                        project_id,
                        body.source,
                        body.target,
                        body.label.strip(),
                        body.notes,
                        1,
                        0,
                        now(),
                        now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "This connection already exists") from exc
            after = require(db, "overview_edges", identity)
            revision(
                db,
                identity,
                "create_overview_connection",
                1,
                None,
                after,
                "User-authored connection, not scientific validation",
            )
            return after

    @app.patch("/api/overview/connections/{edge_id}")
    def edit_connection(edge_id: str, body: MapEdgeEdit):
        if not body.label.strip():
            raise HTTPException(422, "Connection label cannot be blank")
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            before = require(db, "overview_edges", edge_id)
            if before["version"] != body.expected_version:
                raise HTTPException(409, "Connection changed; refresh before saving")
            try:
                db.execute(
                    "UPDATE overview_edges SET label=?,notes=?,archived=?,version=version+1,updated_at=? WHERE id=?",
                    (body.label.strip(), body.notes, int(body.archived), now(), edge_id),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "This connection already exists") from exc
            after = require(db, "overview_edges", edge_id)
            revision(db, edge_id, "edit_overview_connection", after["version"], before, after)
            return after

    return add_paper
