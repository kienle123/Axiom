"""Intra-document heterogeneous graph, Personalized PageRank, and bridge path discovery."""

import heapq
import math
import re
from collections import Counter, defaultdict

from ..core.config import get_config as get_core_config
from ..extraction.experimental import (
    extract_figure_refs,
    extract_methods_pointers,
    resolve_methods_pointer,
)
from ..extraction.indices import search_normalize, search_tokens
from .config import get_config

_CFG = get_config()
_GCFG = _CFG.doc_graph

GRAPH_VERSION = "doc-graph-v3"
_CITATION_KEY = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9,.;:\-\s]{0,28})\]")
_SKIP_ROLES = frozenset(_GCFG.skip_roles)
_STOP_WORDS = frozenset(get_core_config().stopwords.base) | frozenset(_CFG.stopwords.doc_graph_extra)


class DocumentGraph:
    """In-memory sparse weighted heterogeneous graph G_doc = (V_unit U V_ent U V_cit, E, W)."""

    def __init__(
        self,
        units: list[dict],
        edges_det: list | None = None,
        alias_index: list[dict] | None = None,
        definition_glossary: list[dict] | None = None,
        unit_vectors: dict[str, list[float]] | None = None,
        node_units: dict[str, str] | None = None,
        acronym_index: list[dict] | None = None,
        quantity_index: list[dict] | None = None,
    ):
        self.units = {u["id"]: u for u in units}
        self.labels: dict[str, str] = {}
        self.unit_entities: dict[str, set[str]] = defaultdict(set)
        self._adj: dict[str, dict[str, float]] = defaultdict(dict)

        content_units = [u for u in units if u.get("role") not in _SKIP_ROLES]
        for u in content_units:
            node = f"u:{u['id']}"
            self._adj.setdefault(node, {})
            label = f"{u.get('role', 'unit')} {u.get('label', '')}".strip()
            self.labels[node] = label

        def add_edge(left: str, right: str, weight: float) -> None:
            if left == right or weight <= 0:
                return
            self._adj[left][right] = self._adj[left].get(right, 0.0) + weight
            self._adj[right][left] = self._adj[right].get(left, 0.0) + weight

        # 1. Explicit deterministic dependency edges + same-section ordinal proximity.
        by_node = node_units or {}
        for edge in edges_det or []:
            src = edge.source_key if hasattr(edge, "source_key") else edge.get("source_key")
            tgt = edge.target_key if hasattr(edge, "target_key") else edge.get("target_key")
            u_src = by_node.get(src)
            u_tgt = by_node.get(tgt)
            if u_src in self.units and u_tgt in self.units:
                add_edge(f"u:{u_src}", f"u:{u_tgt}", _GCFG.deterministic_edge_weight)

        for i, u in enumerate(content_units):
            for offset in range(1, _GCFG.proximity_window + 1):
                if i + offset >= len(content_units):
                    break
                v = content_units[i + offset]
                if u.get("section") == v.get("section") and u.get("scope") == v.get("scope"):
                    add_edge(f"u:{u['id']}", f"u:{v['id']}", math.exp(-_GCFG.proximity_decay * offset))

        # 2. Unit-Entity bipartite edges (aliases, glossary terms, high-IDF terms).
        unit_tokens: dict[str, list[str]] = {}
        df: Counter[str] = Counter()
        for u in content_units:
            toks = [t for t in search_tokens(u.get("text") or "") if t not in _STOP_WORDS and len(t) >= 4]
            unit_tokens[u["id"]] = toks
            for tok in set(toks):
                df[tok] += 1
        num_units = max(len(content_units), 1)
        term_idf = {tok: math.log((1 + num_units) / (1 + count)) + 1.0 for tok, count in df.items()}

        def link_entity(unit_id: str, key: str, display: str, weight: float) -> None:
            ent = f"e:{key}"
            self.labels.setdefault(ent, display)
            self.unit_entities[unit_id].add(key)
            add_edge(f"u:{unit_id}", ent, weight)

        for item in alias_index or []:
            if item["unit_id"] in self.units:
                link_entity(
                    item["unit_id"], item["key"], item.get("title") or item["key"], _GCFG.alias_weight
                )
        for item in definition_glossary or []:
            if item["unit_id"] in self.units:
                link_entity(
                    item["unit_id"], item["key"], item.get("term") or item["key"], _GCFG.glossary_weight
                )
        for item in acronym_index or []:
            if item["unit_id"] in self.units:
                link_entity(
                    item["unit_id"],
                    f"acr:{item['key']}",
                    item.get("acronym") or item["key"],
                    _GCFG.acronym_weight,
                )
        qty_df: Counter[str] = Counter(
            item["key"] for item in (quantity_index or []) if item["unit_id"] in self.units
        )
        for item in quantity_index or []:
            if item["unit_id"] in self.units and (
                item.get("kind") in ("measurement", "stat")
                or (item.get("kind") == "parameter" and qty_df[item["key"]] >= 2)
            ):
                link_entity(
                    item["unit_id"], item["key"], item.get("raw") or item["key"], _GCFG.quantity_weight
                )

        # Link any unit mentioning registered alias/glossary/acronym keys directly.
        registered_keys = [(row["key"], row.get("title") or row["key"]) for row in (alias_index or [])] + [
            (row["key"], row.get("term") or row["key"]) for row in (definition_glossary or [])
        ]
        acronym_patterns = [
            (
                f"acr:{row['key']}",
                row.get("acronym") or row["key"],
                re.compile(rf"\b{re.escape(row['acronym'])}\b"),
            )
            for row in (acronym_index or [])
            if row.get("acronym") and len(row["acronym"]) >= 2
        ]
        fig_by_label = {
            (u["role"], (u.get("label") or "").lower()): u["id"]
            for u in content_units
            if u.get("role") in ("figure", "table") and u.get("label")
        }
        for u in content_units:
            raw_text = u.get("text") or ""
            norm_text = search_normalize(raw_text)
            for key, display in registered_keys:
                if len(key) >= 4 and key in norm_text:
                    link_entity(u["id"], key, display, _GCFG.mention_registered_weight)
            for akey, adisplay, apat in acronym_patterns:
                if apat.search(raw_text):
                    link_entity(u["id"], akey, adisplay, _GCFG.mention_acronym_weight)
            # Figure / Table empirical hub edges (Claim <-> Figure/Table <-> Methods).
            for ref in extract_figure_refs(raw_text):
                fig_uid = fig_by_label.get((ref["kind"], ref["label"]))
                if fig_uid and fig_uid != u["id"]:
                    add_edge(f"u:{u['id']}", f"u:{fig_uid}", _GCFG.figure_hub_weight)
            # Resolved Methods / Supplementary pointer edges (Claim/Result <-> Methods unit).
            for ptr in extract_methods_pointers(raw_text):
                target_m = resolve_methods_pointer(ptr, content_units, raw_text)
                if target_m and target_m["id"] != u["id"]:
                    add_edge(f"u:{u['id']}", f"u:{target_m['id']}", _GCFG.methods_hub_weight)

        # High-IDF shared content terms (appear in >= 2 units).
        for u in content_units:
            counts = Counter(unit_tokens[u["id"]])
            scored = sorted(
                ((counts[t] * term_idf[t], t) for t in counts if df[t] >= 2 and term_idf[t] >= _GCFG.idf_min),
                key=lambda item: (-item[0], item[1]),
            )[: _GCFG.idf_top_k]
            for weight, term in scored:
                link_entity(u["id"], term, term, min(weight, _GCFG.idf_weight_cap))

        # 3. Co-citation edges from bracketed citation keys.
        cit_units: dict[str, list[str]] = defaultdict(list)
        for u in content_units:
            text = u.get("text") or ""
            for m in _CITATION_KEY.finditer(text):
                raw = m.group(1)
                for part in re.split(r"[,;]+", raw):
                    ckey = part.strip()
                    if ckey and re.fullmatch(r"\d{1,3}|[A-Za-z][\w+\-]{1,12}\d{0,4}", ckey):
                        cit_units[ckey].append(u["id"])
        for ckey, uids in cit_units.items():
            unique_uids = list(dict.fromkeys(uids))
            if len(unique_uids) < 2:
                continue
            cit_node = f"c:{ckey}"
            self.labels[cit_node] = f"[{ckey}]"
            cit_weight = _GCFG.cocitation_numerator / math.log(2.0 + len(unique_uids))
            for uid_item in unique_uids:
                add_edge(f"u:{uid_item}", cit_node, cit_weight)

        # 4. Sparse semantic k-NN edges if unit vectors are provided.
        if unit_vectors:
            ids = sorted(uid_item for uid_item in unit_vectors if uid_item in self.units)
            for i, left_id in enumerate(ids):
                lv = unit_vectors[left_id]
                sims: list[tuple[float, str]] = []
                for right_id in ids:
                    if left_id == right_id:
                        continue
                    rv = unit_vectors[right_id]
                    sim = sum(a * b for a, b in zip(lv, rv))
                    if sim >= _GCFG.knn_min_similarity:
                        sims.append((sim, right_id))
                sims.sort(key=lambda item: (-item[0], item[1]))
                for sim, right_id in sims[: _GCFG.knn_top_k]:
                    add_edge(f"u:{left_id}", f"u:{right_id}", sim)

        # Precompute row-normalized transition weights P(v -> w) deterministically.
        self.nodes = sorted(self._adj)
        self._trans: dict[str, list[tuple[str, float]]] = {}
        for node in self.nodes:
            nbrs = self._adj[node]
            total = sum(nbrs.values())
            if total > 0:
                self._trans[node] = sorted(
                    ((nbr, w / total) for nbr, w in nbrs.items()),
                    key=lambda item: item[0],
                )
            else:
                self._trans[node] = []

    def personalized_pagerank(
        self,
        seed_weights: dict[str, float],
        gamma: float | None = None,
        steps: int | None = None,
    ) -> dict[str, float]:
        """Run PPR over G_doc and return normalized scores for unit nodes."""
        damping = _GCFG.ppr_gamma if gamma is None else gamma
        n_steps = _GCFG.ppr_steps if steps is None else steps
        vec_seed = {node: w for node, w in seed_weights.items() if node in self._adj and w > 0}
        total = sum(vec_seed.values())
        if total <= 0:
            return {}
        teleport = {node: w / total for node, w in vec_seed.items()}
        rank = dict(teleport)

        for _ in range(n_steps):
            nxt: dict[str, float] = {node: (1.0 - damping) * w for node, w in teleport.items()}
            for node, mass in rank.items():
                edges = self._trans.get(node)
                if not edges or mass <= 0:
                    continue
                for target, prob in edges:
                    nxt[target] = nxt.get(target, 0.0) + damping * mass * prob
            rank = nxt

        unit_scores = {node[2:]: score for node, score in rank.items() if node.startswith("u:") and score > 0}
        max_score = max(unit_scores.values(), default=0.0)
        if max_score <= 0:
            return {}
        return {uid_item: round(score / max_score, 6) for uid_item, score in unit_scores.items()}

    def shortest_bridge_path(
        self,
        source_unit_id: str,
        target_unit_id: str,
        max_hops: int | None = None,
    ) -> list[str]:
        """Return readable intermediate bridge labels when hop count >= 2."""
        hop_cap = _GCFG.bridge_max_hops if max_hops is None else max_hops
        start = f"u:{source_unit_id}"
        goal = f"u:{target_unit_id}"
        if start not in self._adj or goal not in self._adj or start == goal:
            return []

        heap: list[tuple[float, int, str]] = [(0.0, 0, start)]
        best_cost: dict[str, float] = {start: 0.0}
        parent: dict[str, str | None] = {start: None}

        while heap:
            cost, hops, node = heapq.heappop(heap)
            if node == goal:
                path: list[str] = []
                cur: str | None = goal
                while cur is not None:
                    path.append(cur)
                    cur = parent[cur]
                path.reverse()
                if len(path) < 3:
                    return []
                intermediates = path[1:-1]
                return [self.labels.get(item, item) for item in intermediates]
            if cost > best_cost.get(node, float("inf")) or hops >= hop_cap:
                continue
            for nbr, prob in self._trans.get(node, ()):
                step_cost = -math.log(max(prob, 1e-6))
                cand_cost = cost + step_cost
                if cand_cost < best_cost.get(nbr, float("inf")):
                    best_cost[nbr] = cand_cost
                    parent[nbr] = node
                    heapq.heappush(heap, (cand_cost, hops + 1, nbr))
        return []
