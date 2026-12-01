"""Keep one complete machine extraction per paper and preserve user work."""

import json

from ..core.store import dump
from .duplicates import tracked_node_matches


def saved_proposals(db, document_id):
    rows = db.execute(
        """SELECT p.*,COALESCE(g.archived,0) archived,g.payload presentation
           FROM proposals p LEFT JOIN graph_customizations g ON g.entity_id=p.id
           WHERE p.document_id=?""",
        (document_id,),
    ).fetchall()
    manually_removed = {
        row[0]
        for row in db.execute(
            """SELECT DISTINCT r.entity_id FROM revisions r JOIN proposals p ON p.id=r.entity_id
           WHERE p.document_id=? AND r.action IN ('delete_graph_node','delete_graph_edge')""",
            (document_id,),
        )
    }
    saved = set()
    for row in rows:
        if row["status"] != "pending" or row["id"] in manually_removed:
            saved.add(row["id"])
        elif row["kind"] == "node":
            presentation = json.loads(row["presentation"] or "{}")
            if row["version"] > 1 or presentation.get("name") or presentation.get("summary"):
                saved.add(row["id"])
        elif json.loads(row["payload"]).get("human_authored"):
            saved.add(row["id"])
    for row in rows:
        if row["kind"] == "edge" and row["status"] == "pending" and row["id"] in saved:
            edge = json.loads(row["payload"])
            saved.update((edge["source"], edge["target"]))
    return rows, saved


def saved_pending_matches(db, rows, saved):
    return tracked_node_matches(
        db,
        (
            row
            for row in rows
            if row["id"] in saved
            and row["kind"] == "node"
            and row["status"] == "pending"
            and not row["archived"]
        ),
    )


def discard_superseded_extractions(db, document_id):
    """Run in the same transaction as a successful extraction, or a backed-up maintenance update."""
    runs = db.execute(
        """SELECT id,status,config FROM runs WHERE document_id=? AND status!='running'
           ORDER BY created_at DESC,rowid DESC""",
        (document_id,),
    ).fetchall()
    current = next((index for index, run in enumerate(runs) if run["status"] == "complete"), None)
    if current is None:
        return {"runs": 0, "proposals": 0, "provenance_records": 0}
    # A failed attempt leaves the last successful graph available.
    superseded = {run["id"]: run for run in runs[current + 1 :]}
    if not superseded:
        return {"runs": 0, "proposals": 0, "provenance_records": 0}

    rows, saved = saved_proposals(db, document_id)
    # Links kept in the graph still need both endpoints, including any older draft.
    for row in rows:
        if (
            row["kind"] == "edge"
            and row["status"] == "pending"
            and (row["run_id"] not in superseded or row["id"] in saved)
        ):
            edge = json.loads(row["payload"])
            saved.update((edge["source"], edge["target"]))

    discarded = []
    provenance = set()
    for row in rows:
        if row["run_id"] in superseded:
            if row["id"] in saved:
                provenance.add(row["run_id"])
            else:
                discarded.append((row["id"],))
    db.executemany("DELETE FROM revisions WHERE entity_id=?", discarded)
    db.executemany("DELETE FROM graph_customizations WHERE entity_id=?", discarded)
    db.executemany("DELETE FROM proposals WHERE id=?", discarded)

    deleted_runs = set(superseded) - provenance
    db.executemany("DELETE FROM runs WHERE id=?", [(key,) for key in deleted_runs])
    trimmed = 0
    for key in provenance:
        run = superseded[key]
        if run["status"] == "superseded":
            continue
        config = json.loads(run["config"])
        lineage = {
            field: config[field]
            for field in ("schema_version", "model", "paper_kind_requested", "paper_kind")
            if field in config
        }
        db.execute(
            "UPDATE runs SET status='superseded',config=?,input='[]',output=NULL,error=NULL WHERE id=?",
            (dump(lineage), key),
        )
        trimmed += 1
    return {"runs": len(deleted_runs), "proposals": len(discarded), "provenance_records": trimmed}
