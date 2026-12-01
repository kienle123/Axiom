"""Same-paper scattered-support retrieval and source-anchored suggestions for offline review."""

import hashlib
import json
import math
import re
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from itertools import islice

from ..core.config import get_config as get_core_config
from ..extraction.chunking import Unit
from ..extraction.experimental import build_quantity_index, extract_acronyms
from ..extraction.indices import (
    build_alias_index,
    build_definition_glossary,
    lookup_deterministic_matches,
    search_tokens,
)
from ..extraction.local_nlp import ROLE_PRIORS, decompose_facets_batch, has_guardrail_flags
from .config import get_config
from .doc_graph import DocumentGraph
from .semantic_model import BATCH_SIZE, DIMENSIONS, MODEL, Encoder, SemanticUnavailable

_CFG = get_config()
_SCFG = _CFG.semantic

_RETRIEVAL_LOCK = threading.Lock()
SUPPORT_VERSION = "offline-meta-v2"
MIN_SIMILARITY = _SCFG.min_similarity
MAX_QUERIES_PER_KIND = _SCFG.max_queries_per_kind
MATCHES_PER_QUERY = _SCFG.matches_per_query
RRF_K = _SCFG.rrf_k
SUBMODULAR_BETA = _SCFG.submodular_beta
MARGINAL_MIN = _SCFG.marginal_min
MMR_THRESHOLD = _SCFG.mmr_threshold
MMR_PENALTY = _SCFG.mmr_penalty

QUERY_TYPES = set(_SCFG.query_types)
REFERENCE_KINDS = tuple(_SCFG.reference_kinds)
_STOP_WORDS = frozenset(get_core_config().stopwords.base) | frozenset(_CFG.stopwords.semantic_extra)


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

        # Mean normalized vector per unit for sparse k-NN graph construction and MMR diversity.
        self.unit_vectors: dict[str, list[float]] = {}
        grouped: dict[str, list[int]] = defaultdict(list)
        for idx, (chunk, _, _) in enumerate(self.rows):
            grouped[chunk["unit_id"]].append(idx)
        for unit_id, indices in grouped.items():
            vec = self.vectors[indices].mean(axis=0)
            norm = float(np.linalg.norm(vec))
            if norm > 1e-12:
                vec = vec / norm
            self.unit_vectors[unit_id] = vec.tolist()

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

    def score_text(
        self, query_text: str, excluded: set[str], self_passages: set[str]
    ) -> dict[str, tuple[float, dict]]:
        if not self.rows:
            return {}
        query_tokens = [tokens for _, _, tokens in islice(self.encoder.windows(query_text), BATCH_SIZE)]
        if not query_tokens:
            return {}
        scores = (self.vectors @ self.encoder.embed(query_tokens).T).max(axis=1)
        by_unit: dict[str, tuple[float, dict]] = {}
        for index, raw_score in enumerate(scores):
            chunk, start, end = self.rows[index]
            unit_id = chunk["unit_id"]
            if unit_id in excluded or self_passages.intersection(a["passage_id"] for a in chunk["anchors"]):
                continue
            score = float(raw_score)
            prev = by_unit.get(unit_id)
            if prev is None or score > prev[0]:
                by_unit[unit_id] = (score, {"chunk": chunk, "start": start, "end": end})
        return by_unit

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


def _build_bm25_index(chunks: list[dict]):
    postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
    doc_lens: list[int] = []
    df: Counter[str] = Counter()
    for idx, chunk in enumerate(chunks):
        toks = [t for t in search_tokens(chunk["text"]) if t not in _STOP_WORDS and len(t) >= 2]
        doc_lens.append(len(toks))
        if not toks:
            continue
        tf = Counter(toks)
        for tok, count in tf.items():
            df[tok] += 1
            postings[tok].append((idx, count))
    n_docs = max(len(chunks), 1)
    idf = {tok: math.log(1.0 + (n_docs - count + 0.5) / (count + 0.5)) for tok, count in df.items()}
    avgdl = (sum(doc_lens) / n_docs) or 1.0
    return postings, doc_lens, idf, avgdl


def _bm25_best_span(chunk_text: str, q_terms: set[str]) -> tuple[int, int]:
    """Select sentence span in chunk with highest query-token concentration."""
    if not chunk_text:
        return 0, 0
    best_start, best_end, best_hits = 0, min(len(chunk_text), 480), -1
    for m in re.finditer(r"[^.!?\n]+(?:[.!?]+|\n|$)", chunk_text):
        span_text = m.group(0).strip()
        if not span_text:
            continue
        toks = set(search_tokens(span_text))
        hits = len(toks & q_terms)
        if hits > best_hits:
            best_hits = hits
            best_start = m.start()
            best_end = min(len(chunk_text), m.end())
    return best_start, best_end


def _bm25_channel(
    chunks: list[dict],
    chunk_passages: list[set[str]],
    postings: dict[str, list[tuple[int, int]]],
    doc_lens: list[int],
    idf: dict[str, float],
    avgdl: float,
    facet_text: str,
    excluded: set[str],
    self_passages: set[str],
) -> dict[str, tuple[float, int]]:
    q_toks = [t for t in search_tokens(facet_text) if t not in _STOP_WORDS and len(t) >= 2]
    if not q_toks:
        return {}
    q_set = set(q_toks)
    k1, b = 1.5, 0.75
    chunk_scores: dict[int, float] = defaultdict(float)
    base_norm = 1.0 - b
    for term in q_set:
        plist = postings.get(term)
        if not plist:
            continue
        term_idf = idf.get(term, 0.5)
        for chunk_idx, f in plist:
            dl = doc_lens[chunk_idx]
            chunk_scores[chunk_idx] += term_idf * (f * (k1 + 1.0)) / (f + k1 * (base_norm + b * dl / avgdl))
    best_by_unit: dict[str, tuple[float, int]] = {}
    for chunk_idx, score in chunk_scores.items():
        if score <= 0:
            continue
        unit_id = chunks[chunk_idx]["unit_id"]
        if unit_id in excluded or (self_passages and not self_passages.isdisjoint(chunk_passages[chunk_idx])):
            continue
        prev = best_by_unit.get(unit_id)
        if prev is None or score > prev[0]:
            best_by_unit[unit_id] = (score, chunk_idx)
    return best_by_unit


def _cycle_risk(edges, source_unit_id: str, candidate_unit_id: str, node_units: dict[str, str]) -> bool:
    """Check whether adding a reasoning dependency from source -> candidate closes a cycle."""
    adj: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.type.value in ("requires", "derived_from", "proved_by"):
            su = node_units.get(edge.source_key)
            tu = node_units.get(edge.target_key)
            if su and tu:
                adj[su].add(tu)
    pending = [candidate_unit_id]
    visited = set()
    while pending:
        cur = pending.pop()
        if cur == source_unit_id:
            return True
        if cur not in visited:
            visited.add(cur)
            pending.extend(adj.get(cur, ()))
    return False


def _rank_meta_bundles(
    analysis: dict,
    extraction,
    *,
    corpus: Corpus | None = None,
    limit: int = MATCHES_PER_QUERY,
    min_score: float = MIN_SIMILARITY,
) -> list[dict]:
    units_by_id = {u["id"]: u for u in analysis["units"]}
    chunks = [
        c for c in analysis["chunks"] if c["role"] not in ("section", "bibliography") and c.get("anchors")
    ]
    chunks_by_unit: dict[str, list[dict]] = defaultdict(list)
    for c in chunks:
        chunks_by_unit[c["unit_id"]].append(c)

    alias_index = analysis.get("alias_index")
    if alias_index is None:
        alias_index = build_alias_index(analysis["units"])
    glossary = analysis.get("definition_glossary")
    if glossary is None:
        glossary = build_definition_glossary(analysis["units"])
    acronym_index = analysis.get("acronym_index")
    if acronym_index is None:
        acronym_index = extract_acronyms(analysis["units"])
    quantity_index = analysis.get("quantity_index")
    if quantity_index is None:
        quantity_index = build_quantity_index(analysis["units"])

    node_units = analysis.get("node_units") or {}
    neighbors: dict[str, set[str]] = defaultdict(set)
    for edge in extraction.edges:
        left, right = node_units.get(edge.source_key), node_units.get(edge.target_key)
        if left and right:
            neighbors[left].add(right)
            neighbors[right].add(left)

    chunk_passages = [{a["passage_id"] for a in c["anchors"]} for c in chunks]
    postings, doc_lens, idf, avgdl = _build_bm25_index(chunks)
    unit_vectors = corpus.unit_vectors if corpus else None
    doc_graph = DocumentGraph(
        analysis["units"],
        extraction.edges,
        alias_index,
        glossary,
        unit_vectors=unit_vectors,
        node_units=node_units,
        acronym_index=acronym_index,
        quantity_index=quantity_index,
    )

    non_content = {
        u["id"]
        for u in analysis["units"]
        if u.get("role") in ("section", "bibliography") or not u.get("parts")
    }
    queries = review_queries(analysis, extraction)
    facet_batches = decompose_facets_batch([q.text for q in queries], idf=idf)
    suggestions: list[dict] = []

    for q_idx, query in enumerate(queries):
        q_unit = units_by_id.get(query.unit_id)
        excluded = {query.unit_id, *neighbors.get(query.unit_id, ()), *non_content}
        if q_unit and q_unit.get("goal_unit_id"):
            excluded.add(q_unit["goal_unit_id"])
        self_passages = {anchor["passage_id"] for anchor in query.anchors}
        for uid_item, udata in units_by_id.items():
            if any(part["passage_id"] in self_passages for part in udata.get("parts") or ()):
                excluded.add(uid_item)

        facets = facet_batches[q_idx]
        if not facets:
            facets = [
                {"kind": "claim", "text": query.text, "weight": 1.0, "tokens": search_tokens(query.text)}
            ]
        all_q_terms = {
            t for facet in facets for t in facet.get("tokens", ()) if t not in _STOP_WORDS and len(t) >= 2
        } or {t for t in search_tokens(query.text) if t not in _STOP_WORDS and len(t) >= 2}

        # Track Stage 2 RRF scores per (facet_idx, unit_id), contributing channels, and best span.
        facet_cov: dict[int, dict[str, float]] = {}
        unit_rrf_total: dict[str, float] = defaultdict(float)
        unit_channels: dict[str, set[str]] = defaultdict(set)
        unit_best_facet: dict[str, tuple[float, str]] = {}
        unit_best_span: dict[str, tuple[float, dict]] = {}
        unit_bm25_chunk: dict[str, int] = {}
        unit_det_score: dict[str, float] = {}
        unit_minilm_score: dict[str, float] = {}

        for f_idx, facet in enumerate(facets):
            f_kind = facet["kind"]
            f_text = facet["text"]
            priors = ROLE_PRIORS.get(f_kind, {})

            bm25_hits = _bm25_channel(
                chunks, chunk_passages, postings, doc_lens, idf, avgdl, f_text, excluded, self_passages
            )
            det_hits = lookup_deterministic_matches(
                f_text,
                f_kind,
                alias_index,
                glossary,
                excluded,
                acronym_index=acronym_index,
                quantity_index=quantity_index,
            )
            minilm_hits = corpus.score_text(f_text, excluded, self_passages) if corpus else {}

            ranked_a = sorted(bm25_hits.items(), key=lambda kv: (-kv[1][0], kv[0]))
            ranked_b = sorted(minilm_hits.items(), key=lambda kv: (-kv[1][0], kv[0]))
            ranked_c = [(row["unit_id"], row) for row in det_hits]

            rank_map_a = {uid_item: rank for rank, (uid_item, _) in enumerate(ranked_a, 1)}
            rank_map_b = {uid_item: rank for rank, (uid_item, _) in enumerate(ranked_b, 1)}
            rank_map_c = {uid_item: rank for rank, (uid_item, _) in enumerate(ranked_c, 1)}

            cw = _SCFG.channel_weights
            if f_kind == "alias":
                weights = cw.alias
            elif f_kind == "definition":
                weights = cw.definition
            elif f_kind == "condition":
                weights = cw.condition
            else:
                weights = cw.default

            cand_uids = set(rank_map_a) | set(rank_map_b) | set(rank_map_c)
            f_scores: dict[str, float] = {}
            for uid_item in cand_uids:
                udata = units_by_id.get(uid_item)
                if not udata:
                    continue
                prior = priors.get(udata.get("role", ""), _SCFG.default_role_prior)
                rrf = 0.0
                if uid_item in rank_map_a:
                    rrf += weights[0] / (RRF_K + rank_map_a[uid_item])
                    unit_channels[uid_item].add("bm25")
                    _, chunk_idx = bm25_hits[uid_item]
                    unit_bm25_chunk.setdefault(uid_item, chunk_idx)
                if uid_item in rank_map_b:
                    cos_score, meta = minilm_hits[uid_item]
                    unit_minilm_score[uid_item] = max(unit_minilm_score.get(uid_item, 0.0), cos_score)
                    if cos_score > _SCFG.minilm_min_cos:
                        rrf += weights[1] / (RRF_K + rank_map_b[uid_item])
                        unit_channels[uid_item].add("minilm")
                        prev_span = unit_best_span.get(uid_item)
                        if prev_span is None or cos_score >= prev_span[0]:
                            unit_best_span[uid_item] = (cos_score, meta)
                if uid_item in rank_map_c:
                    det_row = next(r for r in det_hits if r["unit_id"] == uid_item)
                    rrf += weights[2] / (RRF_K + rank_map_c[uid_item])
                    unit_channels[uid_item].add(det_row["channel"])
                    unit_det_score[uid_item] = max(unit_det_score.get(uid_item, 0.0), det_row["score"])
                rrf *= prior
                if rrf > 0:
                    f_scores[uid_item] = rrf
                    unit_rrf_total[uid_item] += rrf * facet["weight"]
                    best_f = unit_best_facet.get(uid_item)
                    if best_f is None or rrf * facet["weight"] > best_f[0]:
                        unit_best_facet[uid_item] = (rrf * facet["weight"], f_kind)

            max_f = max(f_scores.values(), default=0.0)
            facet_cov[f_idx] = (
                {uid_item: min(1.0, val / max_f) for uid_item, val in f_scores.items()} if max_f > 0 else {}
            )

        # Stage 3: Personalized PageRank over intra-document heterogeneous graph.
        seeds: dict[str, float] = {f"u:{query.unit_id}": 1.0}
        for ent_key in doc_graph.unit_entities.get(query.unit_id, ()):
            seeds[f"e:{ent_key}"] = _SCFG.ppr_entity_seed_weight
        for uid_item, score in sorted(unit_rrf_total.items(), key=lambda kv: (-kv[1], kv[0]))[
            : _SCFG.ppr_top_rrf_seeds
        ]:
            seeds[f"u:{uid_item}"] = max(
                seeds.get(f"u:{uid_item}", 0.0),
                min(score * _SCFG.ppr_seed_scale, _SCFG.ppr_seed_max),
            )
        ppr_scores = doc_graph.personalized_pagerank(seeds)

        # Pool candidates (apply E(q) exclusion & Stage 5 guardrail filtering before greedy selection).
        top_rrf = [
            u for u, _ in sorted(unit_rrf_total.items(), key=lambda kv: (-kv[1], kv[0]))[: _SCFG.pool_top_rrf]
        ]
        top_ppr = [
            u
            for u, val in sorted(ppr_scores.items(), key=lambda kv: (-kv[1], kv[0]))[: _SCFG.pool_top_ppr]
            if u not in excluded and val >= _SCFG.pool_min_ppr
        ]
        pool = list(dict.fromkeys(top_rrf + top_ppr))

        eligible: list[str] = []
        for uid_item in pool:
            if uid_item in excluded or uid_item not in units_by_id or uid_item not in chunks_by_unit:
                continue
            udata = units_by_id[uid_item]
            span_meta = unit_best_span.get(uid_item)
            if span_meta is None:
                if uid_item in unit_bm25_chunk:
                    chunk = chunks[unit_bm25_chunk[uid_item]]
                    start, end = _bm25_best_span(chunk["text"], all_q_terms)
                    unit_best_span[uid_item] = (1.0, {"chunk": chunk, "start": start, "end": end})
                    span_meta = unit_best_span[uid_item]
                else:
                    chunk = chunks_by_unit[uid_item][0]
                    span_text = chunk["text"]
                    unit_best_span[uid_item] = (0.0, {"chunk": chunk, "start": 0, "end": len(span_text)})
                    span_meta = unit_best_span[uid_item]
            _, meta = span_meta
            span_text = meta["chunk"]["text"][meta["start"] : meta["end"]] or meta["chunk"]["text"]

            flags = has_guardrail_flags(span_text)
            has_det = uid_item in unit_det_score
            if (flags["negated"] or flags["future"] or flags["contrast"]) and not has_det:
                continue
            eligible.append(uid_item)

        # Stage 4: Greedy monotone submodular coverage maximization + soft MMR penalty.
        selected_uids: list[str] = []
        uncovered = {f_idx: 1.0 for f_idx in range(len(facets))}
        max_rrf = max(unit_rrf_total.values(), default=1.0) or 1.0

        for _ in range(limit):
            best_uid = None
            best_gain = -1.0
            for uid_item in eligible:
                if uid_item in selected_uids:
                    continue
                gain = 0.0
                for f_idx, facet in enumerate(facets):
                    cov = facet_cov.get(f_idx, {}).get(uid_item, 0.0)
                    gain += facet["weight"] * cov * uncovered[f_idx]
                ppr = ppr_scores.get(uid_item, 0.0)
                if uid_item not in unit_rrf_total and ppr > 0:
                    unit_channels[uid_item].add("ppr")
                gain += SUBMODULAR_BETA * ppr

                if unit_vectors and selected_uids and uid_item in unit_vectors:
                    uv = unit_vectors[uid_item]
                    max_sim = max(
                        (
                            sum(a * b for a, b in zip(uv, unit_vectors[sel]))
                            for sel in selected_uids
                            if sel in unit_vectors
                        ),
                        default=0.0,
                    )
                    if max_sim > MMR_THRESHOLD:
                        gain *= max(0.1, 1.0 - MMR_PENALTY * max_sim)

                if gain > best_gain or (gain == best_gain and best_uid is not None and uid_item < best_uid):
                    best_gain = gain
                    best_uid = uid_item
            if best_uid is None or best_gain < MARGINAL_MIN:
                break
            selected_uids.append(best_uid)
            for f_idx in range(len(facets)):
                cov = facet_cov.get(f_idx, {}).get(best_uid, 0.0)
                uncovered[f_idx] *= 1.0 - cov

        # Stage 5: Package support bundle with tight immutable anchors, bridges, and cycle warnings.
        matches: list[dict] = []
        for uid_item in selected_uids:
            udata = units_by_id[uid_item]
            unit = Unit(**{k: v for k, v in udata.items() if k not in ("text", "page")})
            _, meta = unit_best_span[uid_item]
            chunk = meta["chunk"]
            c_start = chunk["start"] + meta["start"]
            c_end = chunk["start"] + meta["end"]
            anchors = unit.anchors(c_start, c_end) or unit.anchors(chunk["start"], chunk["end"])
            if not anchors:
                continue
            page = next(
                (part["page"] for part in unit.parts if part["passage_id"] == anchors[0].passage_id),
                unit.page,
            )

            rrf_norm = min(1.0, unit_rrf_total.get(uid_item, 0.0) / max_rrf)
            ppr = ppr_scores.get(uid_item, 0.0)
            det = unit_det_score.get(uid_item, 0.0)
            minilm_cos = unit_minilm_score.get(uid_item, 0.0)
            combined = min(
                1.0,
                max(
                    minilm_cos,
                    det,
                    0.65 * rrf_norm + 0.35 * ppr + (0.15 if len(unit_channels[uid_item]) >= 2 else 0.0),
                ),
            )
            if combined < min_score:
                continue

            bridge = doc_graph.shortest_bridge_path(query.unit_id, uid_item)
            if bridge:
                unit_channels[uid_item].add("bridge")
            channels = sorted(unit_channels[uid_item] or {"ppr"})
            best_facet = unit_best_facet.get(uid_item, (0.0, "bridge" if bridge else "claim"))[1]

            matches.append(
                {
                    "chunk_id": chunk["id"],
                    "unit_id": uid_item,
                    "role": unit.role,
                    "label": unit.label,
                    "page": page,
                    "score": round(combined, 4),
                    "anchors": [a.model_dump() for a in anchors[:3]],
                    "facet": best_facet,
                    "channels": channels,
                    "bridge": bridge,
                    "ppr_score": round(ppr, 4),
                    "cycle_warning": _cycle_risk(extraction.edges, query.unit_id, uid_item, node_units),
                }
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
    return suggestions


def offline_support_evidence(analysis, extraction):
    """Run CPU-only scattered-support meta-algorithm (Stages 0-5, no neural download required)."""
    queries = review_queries(analysis, extraction)
    if not queries:
        return {"status": "no_queries", "model": SUPPORT_VERSION, "suggestions": []}
    started = time.perf_counter()
    suggestions = _rank_meta_bundles(analysis, extraction, corpus=None)
    return {
        "status": "complete",
        "model": SUPPORT_VERSION,
        "seconds": round(time.perf_counter() - started, 3),
        "queries": len(queries),
        "suggestions": suggestions,
    }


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
            suggestions = _rank_meta_bundles(analysis, extraction, corpus=corpus)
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
