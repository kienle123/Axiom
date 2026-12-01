"""Offline cross-paper citation matching and pending external-result edge proposals."""

import json
import re
from collections import defaultdict

from ..core.store import dump, now, revision, uid
from ..extraction.chunking import LABEL
from ..extraction.indices import search_normalize
from ..extraction.pipeline import canonical_kind
from .math_html import ARXIV

_RESULT_KIND = r"Theorems?|Lemmas?|Propositions?|Corollar(?:y|ies)|Claims?|Definitions?"
_CIT_LABEL = r"(?:\d{1,4}|[A-Za-z][A-Za-z0-9+.:_-]{1,20})"
_BRACKET_REF = re.compile(
    rf"\[(?P<label>{_CIT_LABEL}),\s*(?P<kind>{_RESULT_KIND})\s+\(?(?P<num>{LABEL})\)?[^\]]*\]",
    re.I,
)
_OF_BRACKET_REF = re.compile(
    rf"\b(?P<kind>{_RESULT_KIND})\s+\(?(?P<num>{LABEL})\)?\s+(?:of|from|in)\s+(?:Ref\.?\s*)?\[(?P<label>{_CIT_LABEL})\]",
    re.I,
)
_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s<>\"\]]+", re.I)

_ROLE_FOR_KIND = {
    "theorem": "theorem",
    "lemma": "lemma",
    "proposition": "proposition",
    "corollary": "corollary",
    "claim": "claim",
    "definition": "concept",
}


def _base_arxiv(arxiv_id: str | None) -> str | None:
    if not arxiv_id:
        return None
    return re.sub(r"v\d+$", "", arxiv_id.strip().lower())


def _norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    cleaned = doi.strip().lower().rstrip(".,;")
    if cleaned.endswith(")") and cleaned.count(")") > cleaned.count("("):
        cleaned = cleaned[:-1]
    return cleaned or None


def _document_signatures(db) -> list[dict]:
    docs = [dict(r) for r in db.execute("SELECT id, title, filename, metadata FROM documents").fetchall()]
    passages_by_doc: dict[str, str] = {}
    for row in db.execute(
        "SELECT document_id, page, text FROM passages WHERE page <= 2 ORDER BY page, rowid"
    ):
        passages_by_doc[row["document_id"]] = passages_by_doc.get(row["document_id"], "") + " " + row["text"]
    out = []
    for doc in docs:
        meta = json.loads(doc["metadata"]) if doc["metadata"] else {}
        front = f"{doc['filename']} {doc['title']} {passages_by_doc.get(doc['id'], '')}"
        arxiv_hits = {_base_arxiv(a) for a in ARXIV.findall(front)}
        doi_hits = {_norm_doi(d) for d in _DOI_RE.findall(passages_by_doc.get(doc["id"], ""))}
        zotero_dois = {_norm_doi(z.get("doi")) for z in (meta.get("zotero_sources") or ()) if z.get("doi")}
        norm_title = search_normalize(doc["title"])
        out.append(
            {
                "id": doc["id"],
                "title": doc["title"],
                "norm_title": norm_title if len(norm_title) >= 20 and len(norm_title.split()) >= 4 else "",
                "arxiv": {a for a in arxiv_hits if a},
                "doi": {d for d in (doi_hits | zotero_dois) if d},
            }
        )
    return out


def match_workspace_citations(db, document_id: str) -> list[dict]:
    """Match a paper's bibliography entries deterministically against other papers in the workspace."""
    docs = {d["id"]: d for d in _document_signatures(db)}
    by_arxiv: dict[str, set[str]] = defaultdict(set)
    by_doi: dict[str, set[str]] = defaultdict(set)
    for did, sig in docs.items():
        if did == document_id:
            continue
        for a in sig["arxiv"]:
            by_arxiv[a].add(did)
        for d in sig["doi"]:
            by_doi[d].add(did)

    matches: list[dict] = []
    rows = db.execute(
        "SELECT id, label, raw_text, doi, arxiv, linked_document_id FROM citations WHERE document_id=?",
        (document_id,),
    ).fetchall()
    for row in rows:
        target_id = None
        method = None
        if (
            row["linked_document_id"]
            and row["linked_document_id"] in docs
            and row["linked_document_id"] != document_id
        ):
            target_id = row["linked_document_id"]
            method = "user_linked"
        if target_id is None and row["arxiv"]:
            cands = by_arxiv.get(_base_arxiv(row["arxiv"]) or "", set())
            if len(cands) == 1:
                target_id = next(iter(cands))
                method = "arxiv"
        if target_id is None and row["doi"]:
            cands = by_doi.get(_norm_doi(row["doi"]) or "", set())
            if len(cands) == 1:
                target_id = next(iter(cands))
                method = "doi"
        if target_id is None:
            raw_norm = search_normalize(row["raw_text"])
            title_cands = [
                did
                for did, sig in docs.items()
                if did != document_id and sig["norm_title"] and sig["norm_title"] in raw_norm
            ]
            if len(title_cands) == 1:
                target_id = title_cands[0]
                method = "exact_title"
        if target_id and method:
            matches.append(
                {
                    "citation_id": row["id"],
                    "label": row["label"],
                    "target_document_id": target_id,
                    "target_title": docs[target_id]["title"],
                    "method": method,
                }
            )
    return matches


def _active_nodes_for_doc(db, document_id: str) -> list[dict]:
    archived = {
        r[0]
        for r in db.execute(
            "SELECT entity_id FROM graph_customizations WHERE document_id=? AND kind='node' AND archived=1",
            (document_id,),
        )
    }
    nodes = []
    for row in db.execute("SELECT id, document_id, payload FROM nodes WHERE document_id=?", (document_id,)):
        if row["id"] in archived:
            continue
        payload = json.loads(row["payload"])
        if payload.get("type") == "source":
            continue
        nodes.append({"id": row["id"], "document_id": row["document_id"], "candidate": False, **payload})
    for row in db.execute(
        "SELECT id, document_id, payload FROM proposals WHERE document_id=? AND kind='node' AND status='pending'",
        (document_id,),
    ):
        if row["id"] in archived:
            continue
        payload = json.loads(row["payload"])
        if payload.get("type") == "source":
            continue
        nodes.append({"id": row["id"], "document_id": row["document_id"], "candidate": True, **payload})
    return nodes


def discover_cross_paper_links(db, document_id: str) -> dict:
    """Read-only discovery of explicit cited results resolving to another paper in Axiom."""
    cit_matches = match_workspace_citations(db, document_id)
    by_label = {m["label"]: m for m in cit_matches}
    if not by_label:
        return {"citations_matched": 0, "matches": []}

    target_cache: dict[str, list[dict]] = {}
    discovered: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()
    source_nodes = _active_nodes_for_doc(db, document_id)

    for src in source_nodes:
        anchors = src.get("anchors") or []
        if not anchors:
            continue
        text = f"{src.get('statement', '')}\n{src.get('original_statement', '')}"
        refs = []
        for pat in (_BRACKET_REF, _OF_BRACKET_REF):
            for m in pat.finditer(text):
                refs.append((m["label"], canonical_kind(m["kind"]), m["num"]))
        for raw_label, kind, num in refs:
            cit = by_label.get(raw_label.lstrip("0") or raw_label) or by_label.get(raw_label)
            if not cit:
                continue
            target_doc_id = cit["target_document_id"]
            if target_doc_id not in target_cache:
                target_cache[target_doc_id] = _active_nodes_for_doc(db, target_doc_id)
            expected_role = _ROLE_FOR_KIND.get(kind, kind)
            header_re = re.compile(rf"^{re.escape(kind)}\s+{re.escape(num)}(?=[\s.:(]|$)", re.I)
            tgt_cands = [
                t
                for t in target_cache[target_doc_id]
                if t.get("type") == expected_role
                and (
                    header_re.match(t.get("original_statement") or "")
                    or header_re.match(t.get("statement") or "")
                )
            ]
            if len(tgt_cands) != 1:
                continue
            tgt = tgt_cands[0]
            pair = (src["id"], tgt["id"])
            if pair in seen_pairs or src["id"] == tgt["id"]:
                continue
            seen_pairs.add(pair)
            discovered.append(
                {
                    "source_node_id": src["id"],
                    "target_node_id": tgt["id"],
                    "source_document_id": document_id,
                    "target_document_id": target_doc_id,
                    "target_paper_title": cit["target_title"],
                    "citation_label": raw_label,
                    "target_result": f"{kind.title()} {num}",
                    "match_method": cit["method"],
                    "type": "requires",
                    "rationale": f"Cites [{raw_label}] ({kind.title()} {num}) in '{cit['target_title']}' (matched by {cit['method']}). Review the external dependency before accepting.",
                    "anchors": anchors[:1],
                }
            )
    return {"citations_matched": len(cit_matches), "matches": discovered}


def propose_cross_paper_links(db, document_id: str) -> dict:
    """Create non-duplicate pending edge proposals for resolved cross-paper result citations."""
    discovery = discover_cross_paper_links(db, document_id)
    matches = discovery["matches"]
    if not matches:
        return {
            "citations_matched": discovery["citations_matched"],
            "proposed": 0,
            "skipped": 0,
            "matches": [],
        }

    existing = {
        (r["source"], r["target"], r["type"]) for r in db.execute("SELECT source, target, type FROM edges")
    }
    for r in db.execute("SELECT payload FROM proposals WHERE kind='edge' AND status='pending'"):
        p = json.loads(r["payload"])
        existing.add((p["source"], p["target"], p["type"]))

    run_row = db.execute(
        "SELECT id FROM runs WHERE document_id=? ORDER BY created_at DESC LIMIT 1", (document_id,)
    ).fetchone()
    run_id = run_row["id"] if run_row else None
    if not run_id:
        run_id = uid()
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
            (
                run_id,
                document_id,
                "offline",
                "complete",
                dump({"mode": "cross_paper"}),
                "[]",
                None,
                None,
                now(),
            ),
        )

    proposed = 0
    skipped = 0
    for item in matches:
        sig = (item["source_node_id"], item["target_node_id"], item["type"])
        if sig in existing:
            skipped += 1
            continue
        payload = {
            "source": item["source_node_id"],
            "target": item["target_node_id"],
            "type": item["type"],
            "rationale": item["rationale"],
            "anchors": item["anchors"],
            "origin": "cross_paper",
            "inferred": True,
        }
        prop_id = uid()
        db.execute(
            "INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?)",
            (prop_id, document_id, run_id, "edge", dump(payload), "pending", 1, now()),
        )
        revision(db, prop_id, "propose", 1, None, payload)
        existing.add(sig)
        proposed += 1

    return {
        "citations_matched": discovery["citations_matched"],
        "proposed": proposed,
        "skipped": skipped,
        "matches": matches,
    }
