"""Same-paper retrieval and source-anchored suggestions for offline review."""

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from itertools import islice

from .chunking import Unit
from .semantic_model import BATCH_SIZE, DIMENSIONS, MODEL, Encoder, SemanticUnavailable

_RETRIEVAL_LOCK = threading.Lock()
MIN_SIMILARITY = 0.40
MAX_QUERIES_PER_KIND = 24
MATCHES_PER_QUERY = 2
QUERY_TYPES = {
    "theorem",
    "lemma",
    "proposition",
    "corollary",
    "hypothesis",
    "claim",
    "experimental_claim",
    "proof",
    "derivation",
    "mathematical_relation",
}
REFERENCE_KINDS = ("named_result", "unresolved_reference", "ambiguous_reference")


@dataclass(frozen=True)
class Query:
    reason: str
    text: str
    unit_id: str
    page: int | None
    anchors: tuple


def review_queries(analysis, extraction):
    units = {unit["id"]: unit for unit in analysis["units"]}
    connected = {key for edge in extraction.edges for key in (edge.source_key, edge.target_key)}
    seen = set()
    gaps = []
    for kind in REFERENCE_KINDS:
        for issue in analysis["diagnostics"]:
            if issue["kind"] != kind or not issue.get("anchors") or issue["unit_id"] in seen:
                continue
            anchors = tuple(issue["anchors"][:2])
            text = (issue.get("excerpt") or anchors[0]["quote"])[:1500]
            gaps.append(Query(kind, text, issue["unit_id"], issue.get("page"), anchors))
            seen.add(issue["unit_id"])
    isolated = []
    for node in extraction.nodes:
        unit = units.get(analysis["node_units"].get(node.key))
        if (
            not unit
            or unit["id"] in seen
            or node.key in connected
            or node.type.value not in QUERY_TYPES
            or not node.anchors
        ):
            continue
        seen.add(unit["id"])
        isolated.append(
            Query(
                "isolated_node",
                node.statement[:1500],
                unit["id"],
                unit["page"],
                tuple(anchor.model_dump() for anchor in node.anchors[:2]),
            )
        )
    return gaps[:MAX_QUERIES_PER_KIND] + isolated[:MAX_QUERIES_PER_KIND]


class Corpus:
    """Float16 vectors and token-window offsets are disposable, keyed by unchanged chunk text."""

    def __init__(self, analysis, encoder, cache_file):
        import numpy as np

        self.encoder = encoder
        self.units = {unit["id"]: unit for unit in analysis["units"]}
        self.chunks = [
            chunk
            for chunk in analysis["chunks"]
            if chunk["role"] not in ("section", "bibliography") and chunk["anchors"]
        ]
        self.rows = []
        self.cache_hits = 0
        self.embedded_chunks = 0
        self.missing_windows = 0
        cache_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        vectors = []
        with closing(sqlite3.connect(cache_file, timeout=30)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS embeddings(key TEXT PRIMARY KEY, offsets TEXT NOT NULL, vectors BLOB NOT NULL)"
            )
            cache_file.chmod(0o600)
            pending = []
            uncached = {}

            def flush():
                self.missing_windows += len(pending)
                for vector, (key, _) in zip(
                    encoder.embed([tokens for _, tokens in pending]), pending, strict=True
                ):
                    uncached[key][1].append(vector.astype("<f2"))
                pending.clear()

            planned = []
            for chunk in self.chunks:
                key = hashlib.sha256((encoder.identity + "\0" + chunk["text"]).encode()).hexdigest()
                if key in uncached:
                    planned.append((chunk, key))
                    self.cache_hits += 1
                    continue
                row = db.execute("SELECT offsets, vectors FROM embeddings WHERE key=?", (key,)).fetchone()
                value = self.read_vector(row, len(chunk["text"]))
                if value is not None:
                    offsets, matrix = value
                    planned.append((chunk, (offsets, matrix)))
                    self.cache_hits += 1
                    continue
                planned.append((chunk, key))
                offsets = []
                uncached[key] = (offsets, [])
                for start, end, tokens in encoder.windows(chunk["text"]):
                    offsets.append((start, end))
                    pending.append((key, tokens))
                    if len(pending) == BATCH_SIZE:
                        flush()
                self.embedded_chunks += 1
            if pending:
                flush()
            with db:
                for key, (offsets, values) in uncached.items():
                    db.execute(
                        "INSERT OR REPLACE INTO embeddings VALUES(?,?,?)",
                        (key, json.dumps(offsets), np.asarray(values, dtype="<f2").tobytes()),
                    )
            for chunk, entry in planned:
                offsets, values = uncached[entry] if isinstance(entry, str) else entry
                self.rows.extend((chunk, start, end) for start, end in offsets)
                vectors.extend(values)
        self.vectors = np.asarray(vectors, dtype=np.float32).reshape(-1, DIMENSIONS)
        if len(self.vectors):
            self.vectors /= np.maximum(np.linalg.norm(self.vectors, axis=1, keepdims=True), 1e-12)

    @staticmethod
    def read_vector(row, text_len):
        if row is None:
            return None
        import numpy as np

        try:
            offsets = json.loads(row[0])
            if (
                any(not (0 <= a < b <= text_len) for a, b in offsets)
                or len(row[1]) != len(offsets) * DIMENSIONS * 2
            ):
                return None
            matrix = np.frombuffer(row[1], dtype="<f2").reshape(-1, DIMENSIONS)
            return (offsets, matrix) if np.isfinite(matrix).all() else None
        except (TypeError, ValueError):
            return None

    def rank(self, query, limit, *, min_score=-1, excluded_units=()):
        if not self.rows:
            return []
        import numpy as np

        query_tokens = [tokens for _, _, tokens in islice(self.encoder.windows(query.text), BATCH_SIZE)]
        if not query_tokens:
            return []
        scores = (self.vectors @ self.encoder.embed(query_tokens).T).max(axis=1)
        skipped = {query.unit_id, *excluded_units}
        self_passages = {anchor["passage_id"] for anchor in query.anchors}
        results = []
        for index in np.argsort(-scores, kind="stable"):
            score = float(scores[index])
            if score < min_score or len(results) >= limit:
                break
            chunk, start, end = self.rows[index]
            unit_id = chunk["unit_id"]
            if unit_id in skipped or self_passages.intersection(
                anchor["passage_id"] for anchor in chunk["anchors"]
            ):
                continue
            data = self.units[unit_id]
            unit = Unit(**{key: value for key, value in data.items() if key not in ("text", "page")})
            start, end = chunk["start"] + start, chunk["start"] + end
            anchors = unit.anchors(start, end)
            if not anchors:
                continue
            page = next(part["page"] for part in unit.parts if part["passage_id"] == anchors[0].passage_id)
            results.append(
                {
                    "chunk_id": chunk["id"],
                    "unit_id": unit_id,
                    "role": unit.role,
                    "label": unit.label,
                    "page": page,
                    "score": round(score, 4),
                    "anchors": [a.model_dump() for a in anchors[:3]],
                }
            )
            skipped.add(unit_id)
        return results


def review_evidence(analysis, extraction, model_dir, cache_file):
    queries = review_queries(analysis, extraction)
    if not queries:
        return {"status": "no_queries", "model": MODEL, "suggestions": []}
    started = time.perf_counter()
    # Serialize model inference so concurrent extraction requests do not multiply peak memory.
    with _RETRIEVAL_LOCK:
        try:
            encoder = Encoder(model_dir)
            corpus = Corpus(analysis, encoder, cache_file)
            by_node = analysis["node_units"]
            neighbors = {}
            for edge in extraction.edges:
                left, right = by_node.get(edge.source_key), by_node.get(edge.target_key)
                if left and right:
                    neighbors.setdefault(left, set()).add(right)
                    neighbors.setdefault(right, set()).add(left)
            suggestions = []
            for query in queries:
                matches = corpus.rank(
                    query,
                    MATCHES_PER_QUERY,
                    min_score=MIN_SIMILARITY,
                    excluded_units=neighbors.get(query.unit_id, ()),
                )
                if matches:
                    suggestions.append(
                        {
                            "reason": query.reason,
                            "page": query.page,
                            "anchors": list(query.anchors),
                            "matches": matches,
                        }
                    )
            return {
                "status": "complete",
                "model": MODEL,
                "file": encoder.asset.name,
                "seconds": round(time.perf_counter() - started, 3),
                "queries": len(queries),
                "cached_chunks": corpus.cache_hits,
                "embedded_chunks": corpus.embedded_chunks,
                "embedded_windows": corpus.missing_windows,
                "suggestions": suggestions,
            }
        except SemanticUnavailable as exc:
            return {"status": "unavailable", "model": MODEL, "message": str(exc), "suggestions": []}
        except Exception as exc:
            # Third-party inference and disposable-cache errors must not abort structural extraction.
            return {
                "status": "unavailable",
                "model": MODEL,
                "message": f"Local semantic retrieval could not run ({type(exc).__name__}).",
                "suggestions": [],
            }
