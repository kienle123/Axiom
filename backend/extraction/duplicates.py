"""Reuse source-backed scientific records without replacing user corrections."""

import json
from collections import defaultdict

from ..core.store import dump, revision
from ..workspace.graph_editing import customization, save_customization


def node_signature(knowledge):
    if not knowledge.get("original_statement") or not knowledge.get("anchors"):
        return None
    # Passage IDs (not just quotes) distinguish separate statements with the same wording.
    # Review assessments and explanatory notes belong to the record, outside its source identity.
    return json.dumps(
        {key: value for key, value in knowledge.items() if key not in ("key", "notes", "evaluations")},
        sort_keys=True,
        ensure_ascii=False,
    )


def _source_scope(knowledge):
    return {
        key: value
        for key, value in knowledge.items()
        if key not in ("key", "notes", "evaluations", "statement", "latex")
    }


def tracked_node_matches(db, rows):
    """A saved wording edit can replace a recreation of its original draft."""
    matches = defaultdict(set)
    for row in rows:
        data = json.loads(row["payload"])
        signature = node_signature(data)
        if signature is None:
            continue
        matches[signature].add(row["id"])
        if row["version"] <= 1:
            continue
        original = db.execute(
            """SELECT after FROM revisions WHERE entity_id=? AND action='propose'
               ORDER BY created_at,rowid LIMIT 1""",
            (row["id"],),
        ).fetchone()
        if original is None:
            continue
        draft = json.loads(original["after"])
        if _source_scope(draft) == _source_scope(data):
            source_signature = node_signature(draft)
            if source_signature is not None:
                matches[source_signature].add(row["id"])
    return {signature: next(iter(ids)) for signature, ids in matches.items() if len(ids) == 1}


def reviewed_matches(db, document_id):
    return tracked_node_matches(
        db,
        db.execute(
            """SELECT n.id,n.payload,n.version FROM nodes n LEFT JOIN graph_customizations g ON g.entity_id=n.id
           WHERE n.document_id=? AND COALESCE(g.archived,0)=0""",
            (document_id,),
        ),
    )


def retained_matches(db, document_id):
    return tracked_node_matches(
        db,
        db.execute(
            """SELECT p.id,p.payload,p.version FROM proposals p JOIN runs r ON r.id=p.run_id
           LEFT JOIN graph_customizations g ON g.entity_id=p.id
           WHERE p.document_id=? AND r.status='superseded' AND p.kind='node'
           AND p.status='pending' AND COALESCE(g.archived,0)=0""",
            (document_id,),
        ),
    )


def relationship_signature(data):
    return (
        data["source"],
        data["target"],
        data["type"],
        tuple((anchor["passage_id"], anchor["quote"]) for anchor in data.get("anchors", ())),
    )


def existing_relationships(db, document_id):
    # Only exact source-backed scientific links are reused. Distinct support
    # for the same endpoints remains available for review.
    rows = db.execute(
        """SELECT e.source,e.target,e.type,p.payload FROM edges e
           JOIN proposals p ON p.id=e.proposal_id
           LEFT JOIN graph_customizations g ON g.entity_id=e.id
           WHERE p.document_id=? AND COALESCE(g.archived,0)=0
           AND json_extract(g.payload, '$.anchors') IS NULL""",
        (document_id,),
    )
    return {
        relationship_signature({**dict(row), "anchors": anchors})
        for row in rows
        if (anchors := json.loads(row["payload"]).get("anchors"))
    }


def reconcile_latest_proposals(db, *, apply=False):
    """Archive untouched latest-run copies and keep their links on reviewed or saved nodes."""
    report = {"nodes": 0, "reconnected_links": 0, "redundant_links": 0, "papers": 0}
    for document_id, run_id in db.execute(
        """SELECT d.id,(SELECT r.id FROM runs r WHERE r.document_id=d.id AND r.status='complete'
                         ORDER BY r.created_at DESC,r.rowid DESC LIMIT 1) FROM documents d"""
    ).fetchall():
        if not run_id:
            continue
        keepers = {**retained_matches(db, document_id), **reviewed_matches(db, document_id)}
        if not keepers:
            continue
        aliases = {}
        for row in db.execute(
            """SELECT id,payload FROM proposals WHERE run_id=? AND kind='node'
               AND status='pending' AND version=1""",
            (run_id,),
        ):
            meta = customization(db, row["id"])
            if meta["archived"] or meta["payload"].get("name") or meta["payload"].get("summary"):
                continue
            match = keepers.get(node_signature(json.loads(row["payload"])))
            if match:
                aliases[row["id"]] = match
        if not aliases:
            continue

        links = []
        for row in db.execute(
            """SELECT id,run_id,payload,version FROM proposals
               WHERE document_id=? AND kind='edge' AND status='pending'""",
            (document_id,),
        ):
            data = json.loads(row["payload"])
            endpoints = (data["source"], data["target"])
            if not any(endpoint in aliases for endpoint in endpoints):
                continue
            meta = customization(db, row["id"])
            if meta["archived"]:
                continue
            if (
                row["run_id"] != run_id
                or row["version"] != 1
                or data.get("human_authored")
                or meta["version"]
            ):
                for endpoint in endpoints:
                    aliases.pop(endpoint, None)
                continue
            links.append((row, data, meta))
        if not aliases:
            continue

        report["papers"] += 1
        report["nodes"] += len(aliases)
        known = existing_relationships(db, document_id)
        for row, data, meta in links:
            if data["source"] not in aliases and data["target"] not in aliases:
                continue
            after = {
                **data,
                "source": aliases.get(data["source"], data["source"]),
                "target": aliases.get(data["target"], data["target"]),
            }
            signature = relationship_signature(after)
            if after["source"] == after["target"] or signature in known:
                report["redundant_links"] += 1
                if apply:
                    save_customization(
                        db,
                        row["id"],
                        "edge",
                        document_id,
                        meta["version"],
                        deleted=True,
                        action="archive_duplicate_link",
                    )
                continue
            known.add(signature)
            report["reconnected_links"] += 1
            if apply:
                version = row["version"] + 1
                db.execute(
                    "UPDATE proposals SET payload=?,version=? WHERE id=?", (dump(after), version, row["id"])
                )
                revision(
                    db,
                    row["id"],
                    "reuse_saved_endpoint",
                    version,
                    data,
                    after,
                    "Duplicate of a saved source assertion replaced with the saved record. Source evidence retained.",
                )
        if apply:
            for identity, reviewed_id in aliases.items():
                meta = customization(db, identity)
                save_customization(
                    db,
                    identity,
                    "node",
                    document_id,
                    meta["version"],
                    deleted=True,
                    payload={"duplicate_of": reviewed_id},
                    action="archive_duplicate_node",
                )
    return report
