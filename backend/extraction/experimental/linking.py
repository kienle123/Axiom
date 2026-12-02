"""Synthesize provenance-anchored experimental edges (figures, methods, coref, models, controls)."""

import re
from collections import defaultdict

from ..indices import search_normalize, search_tokens
from .classification import _demo_np_overlaps, _shared_content_terms, extract_clause_relations
from .patterns import _EXPECTED_OR_THEORETICAL, _OBSERVED_RESULT_VOICE, EXPERIMENTAL_VERSION
from .quantities import extract_quantities, fold_with_map, quantities_equivalent
from .references import resolve_methods_pointer, subfigure_span


def synthesize_experimental_edges(
    *,
    unit_records: list[dict],
    unit_by_id: dict,
    unit_order: dict[str, int],
    acronym_keys: set[str],
    fig_nodes: dict[tuple[str, str], tuple[object, object]],
    active_records: list[dict],
    node_tiers: dict[str, str],
    edges: list,
    add_node,
    edge,
    enrich_node,
) -> int:
    """Build hardened experimental edges across figures, Methods, quantities, coref, and models."""
    # Map Methods/Supplementary units to existing or lazily-created method nodes for pointer resolution.
    method_node_by_unit: dict[str, object] = {}
    for rec in active_records:
        if rec["node"].type.value == "method":
            method_node_by_unit.setdefault(rec["unit"].id, rec["node"])

    # 5a. Inline Figure / Table citation links.
    for rec in active_records:
        src = rec["node"]
        for ref in rec["fig_refs"]:
            pair = fig_nodes.get((ref["kind"], ref["label"]))
            if not pair:
                continue
            f_node, f_unit = pair
            sub_anchors = list(rec["anchors"][:2])
            if ref["panel"]:
                sub = subfigure_span(f_unit.text, ref["panel"])
                if sub:
                    sub_anchors.extend(f_unit.anchors(sub[0], sub[1])[:1])
                else:
                    sub_anchors.extend(f_unit.anchors()[:1])
            else:
                sub_anchors.extend(f_unit.anchors()[:1])

            if f_node.type.value == "method":
                edge(
                    src,
                    f_node,
                    "uses_method",
                    rec["unit"],
                    sub_anchors,
                    f"Sentence explicitly cites setup/method {ref['raw']}",
                )
            else:
                edge(
                    f_node,
                    src,
                    "supports",
                    rec["unit"],
                    sub_anchors,
                    f"Sentence explicitly cites empirical evidence {ref['raw']}",
                )

    # 5b. Resolved Methods / Supplementary pointer links -> explicit uses_method edges.
    methods_links_count = 0
    for rec in active_records:
        src = rec["node"]
        if src.type.value == "method" and rec["unit"].scope == "methods":
            continue
        for ptr in rec.get("methods_refs") or ():
            target_u_dict = resolve_methods_pointer(ptr, unit_records, rec["text"])
            if not target_u_dict or target_u_dict["id"] == rec["unit"].id:
                continue
            t_uid = target_u_dict["id"]
            t_node = method_node_by_unit.get(t_uid)
            t_unit = unit_by_id.get(t_uid)
            if t_node is None and t_unit is not None:
                t_node = add_node(
                    "method",
                    t_unit,
                    suffix=f"methods-target-{t_uid[:8]}",
                    notes=(
                        f"[tier:supporting] Methods/Supplementary section referenced by {ptr['raw']} "
                        f"({EXPERIMENTAL_VERSION})."
                    ),
                )
                if t_node is not None:
                    enrich_node(t_node, t_unit.text)
                    method_node_by_unit[t_uid] = t_node
                    node_tiers[t_node.key] = "supporting"
            if t_node is not None and t_unit is not None and t_node.key != src.key:
                before = len(edges)
                edge(
                    src,
                    t_node,
                    "uses_method",
                    rec["unit"],
                    [*rec["anchors"][:1], *t_unit.anchors()[:1]],
                    f"Sentence explicitly points to {ptr['raw']}, resolved to {t_unit.section or 'Methods'}",
                )
                if len(edges) > before:
                    methods_links_count += 1

    # 5c. SI-normalized quantity-co-reference links between Figure/Table captions and prose claims.
    fig_quantities: list[tuple[object, object, list[dict]]] = [
        (f_node, f_unit, [q for q in extract_quantities(f_unit.text) if q["kind"] in ("measurement", "stat")])
        for f_node, f_unit in fig_nodes.values()
        if f_node.type.value == "evidence"
    ]
    for rec in active_records:
        src = rec["node"]
        if src.type.value != "experimental_claim":
            continue
        rec_meas = [q for q in rec["quantities"] if q["kind"] in ("measurement", "stat")]
        if not rec_meas:
            continue
        for f_node, f_unit, f_qtys in fig_quantities:
            if f_node.key == src.key:
                continue
            matched_q = next(
                (q for q in rec_meas for fq in f_qtys if quantities_equivalent(q, fq)),
                None,
            )
            if matched_q is not None:
                edge(
                    f_node,
                    src,
                    "supports",
                    rec["unit"],
                    [*rec["anchors"][:1], *f_unit.anchors()[:1]],
                    f"Shared normalized quantitative measurement ({matched_q['raw']}) links caption evidence to claim",
                    inferred=True,
                )

    # 5d. Strict-adjacency (or boundary + verified NP overlap) demonstrative coreference chains.
    for idx, rec in enumerate(active_records):
        if not rec["signals"].get("demo_coref") or idx == 0:
            continue
        prev = active_records[idx - 1]
        cur_ord = unit_order.get(rec["unit"].id, 0)
        prev_ord = unit_order.get(prev["unit"].id, 0)

        strictly_adjacent_same_unit = (
            rec["unit"].id == prev["unit"].id and rec["sent_idx"] - prev["sent_idx"] == 1
        )
        adjacent_block_boundary = (
            cur_ord - prev_ord == 1
            and rec["sent_idx"] == 0
            and prev["sent_idx"] >= max(0, prev.get("unit_sent_count", 1) - 1)
            and _demo_np_overlaps(rec["text"], prev["text"])
        )
        if not (strictly_adjacent_same_unit or adjacent_block_boundary):
            continue

        src = rec["node"]
        tgt = prev["node"]
        if src.key == tgt.key:
            continue
        comb_anchors = [*rec["anchors"][:1], *prev["anchors"][:1]]
        st, tt = src.type.value, tgt.type.value
        if st == "experimental_claim" and tt == "experiment":
            edge(
                src,
                tgt,
                "tested_by",
                rec["unit"],
                comb_anchors,
                "Adjacent demonstrative reference links experimental outcome to its preceding procedure",
                inferred=True,
            )
            edge(
                tgt,
                src,
                "supports",
                rec["unit"],
                comb_anchors,
                "Immediately preceding performed procedure supplies the outcome referenced here",
                inferred=True,
            )
        elif tt == "method" and st in ("experiment", "experimental_claim", "evidence"):
            edge(
                src,
                tgt,
                "uses_method",
                rec["unit"],
                comb_anchors,
                "Adjacent demonstrative reference connects this result to the preceding method or analysis",
                inferred=True,
            )
        elif tt == "assumption" and st in ("method", "experimental_claim", "experiment"):
            edge(
                src,
                tgt,
                "requires",
                rec["unit"],
                comb_anchors,
                "Adjacent demonstrative reference connects this analysis/claim to the preceding assumption",
                inferred=True,
            )
        elif tt == "experimental_claim" and st == "experimental_claim":
            edge(
                tgt,
                src,
                "supports",
                rec["unit"],
                comb_anchors,
                "Adjacent demonstrative reference links this conclusion to the preceding empirical observation",
                inferred=True,
            )

    # 5e. spaCy dependency-bound Observation / Claim <-> Theoretical Model / Bound comparison links.
    model_records = [r for r in active_records if r["node"].type.value in ("model", "hypothesis")]
    # Deduplicate model nodes while keeping all their text spans for matching.
    models_by_key: dict[str, list[dict]] = defaultdict(list)
    for mrec in model_records:
        models_by_key[mrec["node"].key].append(mrec)

    for rec in active_records:
        src = rec["node"]
        if src.type.value not in ("experimental_claim", "experiment"):
            continue
        folded_s, _ = fold_with_map(rec["text"])
        if src.type.value == "experiment" and re.search(r"\btesting\b", folded_s, re.I):
            for mkey, mrecs in models_by_key.items():
                mrec = mrecs[0]
                if src.key == mkey:
                    continue
                if len(_shared_content_terms(rec["text"], mrec["text"])) >= 2 or any(
                    quantities_equivalent(q, mq) for q in rec["quantities"] for mq in mrec["quantities"]
                ):
                    edge(
                        src,
                        mrec["node"],
                        "investigates",
                        rec["unit"],
                        [*rec["anchors"][:1], *mrec["anchors"][:1]],
                        "Performed experiment explicitly tests the stated theoretical model/bound",
                        inferred=True,
                    )
            continue

        if src.type.value != "experimental_claim":
            continue
        if not (rec["signals"].get("contradicts") or rec["signals"].get("supports_theory")):
            continue
        if _EXPECTED_OR_THEORETICAL.search(folded_s):
            continue

        clause_bindings = extract_clause_relations(rec["text"])
        if not clause_bindings:
            continue

        for rel_type, obj_clause in clause_bindings:
            if rel_type == "contradicts" and not (
                rec["signals"].get("has_meas") or _OBSERVED_RESULT_VOICE.search(folded_s)
            ):
                continue
            obj_terms = {t for t in search_tokens(obj_clause) if len(t) >= 3}
            if not obj_terms:
                continue
            # Match ONLY models explicitly referenced inside this verb's bound object clause.
            best_matches: list[tuple[int, dict]] = []
            for mkey, mrecs in models_by_key.items():
                if src.key == mkey:
                    continue
                mrec = mrecs[0]
                folded_t, _ = fold_with_map(mrec["text"])
                if rel_type == "contradicts" and (
                    _EXPECTED_OR_THEORETICAL.search(folded_t)
                    or re.search(r"\b(?:predicts?\s+that.*violat|expected\s+to\s+violat)\b", folded_t, re.I)
                ):
                    continue
                # Compare bound object clause specifically against the model text (including acronyms/names).
                m_terms = {t for t in search_tokens(mrec["text"]) if len(t) >= 3}
                generic_clause = {
                    "model",
                    "models",
                    "theory",
                    "theories",
                    "bound",
                    "hypothesis",
                    "null",
                    "prediction",
                    "with",
                    "that",
                    "from",
                    "all",
                }
                specific_overlap = (obj_terms - generic_clause) & (m_terms - generic_clause)
                # Also check exact proper-noun/label token match (e.g. "Model A" -> "model a", "Baseline-A").
                obj_norm = search_normalize(obj_clause)
                m_norm = search_normalize(mrec["text"])
                named_hit = bool(
                    re.search(
                        r"\b(?:model|baseline|theory|law|scaling-law|method|hypothesis)[\s\-]+[a-z0-9\-]+\b",
                        obj_norm,
                    )
                    and any(
                        nm.group(0) in m_norm
                        for nm in re.finditer(
                            r"\b(?:model|baseline|theory|law|scaling-law|method|hypothesis)[\s\-]+[a-z0-9\-]+\b",
                            obj_norm,
                        )
                    )
                )
                score = len(specific_overlap) + (3 if named_hit else 0)
                if score >= 2 or (named_hit and score >= 3):
                    best_matches.append((score, mrec))

            best_matches.sort(key=lambda item: (-item[0], unit_order.get(item[1]["unit"].id, 0)))
            if best_matches:
                top_score = best_matches[0][0]
                for score, mrec in best_matches:
                    if score < top_score:
                        break
                    edge(
                        src,
                        mrec["node"],
                        rel_type,
                        rec["unit"],
                        [*rec["anchors"][:1], *mrec["anchors"][:1]],
                        (
                            f"Dependency-bound clause ('{obj_clause[:80]}') explicitly "
                            f"{'refutes/violates' if rel_type == 'contradicts' else 'supports/agrees with'} "
                            "the stated model"
                        ),
                        inferred=True,
                    )

    # 5f. Section/proximity-scoped Experiment <-> Method & Control linking (no global fan-out).
    all_experiments = [r for r in active_records if r["node"].type.value == "experiment"]
    all_methods = [r for r in active_records if r["node"].type.value == "method"]
    all_assumptions = [r for r in active_records if r["node"].type.value == "assumption"]

    # Distinguish primary experiments from characterization/control sub-experiments.
    performed_exps = [
        r
        for r in all_experiments
        if r["zone"] != "control_or_check"
        and not re.search(
            r"\b(?:characteri[sz]|calibrat|before\s+running|ablation|control\s+experiment)\b", r["text"], re.I
        )
    ] or all_experiments

    def best_local_experiment(rec: dict, pool: list[dict]) -> dict | None:
        """Select the closest, best-matching experiment by section, proximity, and shared terms/figs."""
        rec_ord = unit_order.get(rec["unit"].id, 0)
        rec_figs = {(f["kind"], f["label"]) for f in rec["fig_refs"]}
        rec_acrs = {acr for acr in acronym_keys if re.search(rf"\b{re.escape(acr)}\b", rec["text"])}
        best: tuple[float, dict | None] = (0.0, None)
        for erec in pool:
            if erec["node"].key == rec["node"].key:
                continue
            e_ord = unit_order.get(erec["unit"].id, 0)
            same_sec = (
                bool(rec["unit"].section)
                and rec["unit"].section.strip().lower() == erec["unit"].section.strip().lower()
            )
            prox = 1.0 / (1.0 + abs(rec_ord - e_ord))
            shared_terms = len(_shared_content_terms(rec["text"], erec["text"]))
            e_figs = {(f["kind"], f["label"]) for f in erec["fig_refs"]}
            e_acrs = {acr for acr in acronym_keys if re.search(rf"\b{re.escape(acr)}\b", erec["text"])}
            shared_figs = len(rec_figs & e_figs)
            shared_acrs = len(rec_acrs & e_acrs)
            affinity = (
                (2.5 if same_sec else 0.0)
                + 1.5 * prox
                + 1.2 * min(shared_terms, 3)
                + 2.0 * shared_figs
                + 1.5 * shared_acrs
            )
            # Require at least same-section proximity OR explicit topical/figure/acronym link.
            if (same_sec or shared_terms >= 1 or shared_figs >= 1 or shared_acrs >= 1) and affinity > best[0]:
                best = (affinity, erec)
        return best[1] if best[0] >= 1.5 else None

    for mrec in all_methods:
        if mrec["zone"] == "statistical_analysis":
            continue
        target_exp = best_local_experiment(mrec, performed_exps)
        if target_exp is not None:
            edge(
                target_exp["node"],
                mrec["node"],
                "uses_method",
                mrec["unit"],
                [*mrec["anchors"][:1], *target_exp["anchors"][:1]],
                "Section/proximity-scoped apparatus or protocol method used by this experiment",
                inferred=True,
            )

    for crec in all_experiments:
        if crec in performed_exps:
            continue
        target_exp = best_local_experiment(crec, performed_exps)
        if target_exp is None and len(performed_exps) == 1:
            only_exp = performed_exps[0]
            if abs(unit_order.get(crec["unit"].id, 0) - unit_order.get(only_exp["unit"].id, 0)) <= 4:
                target_exp = only_exp
        if target_exp is not None:
            edge(
                crec["node"],
                target_exp["node"],
                "supports",
                crec["unit"],
                [*crec["anchors"][:1], *target_exp["anchors"][:1]],
                "Scoped characterization, ablation, or control experiment supports this experiment",
                inferred=True,
            )

    # Link statistical methods & assumptions to matching statistical claims (scoped by order or >=2 terms).
    for rec in active_records:
        if rec["node"].type.value != "experimental_claim":
            continue
        if not (rec["signals"].get("statistical") or rec["signals"].get("contradicts")):
            continue
        r_pos = (unit_order.get(rec["unit"].id, 0), rec["sent_idx"])
        for arec in all_assumptions:
            if len(_shared_content_terms(rec["text"], arec["text"])) >= 2:
                edge(
                    rec["node"],
                    arec["node"],
                    "requires",
                    rec["unit"],
                    [*rec["anchors"][:1], *arec["anchors"][:1]],
                    "Experimental claim references or depends on the stated statistical/experimental assumption",
                    inferred=True,
                )
        for mrec in all_methods:
            if mrec["zone"] != "statistical_analysis":
                continue
            m_pos = (unit_order.get(mrec["unit"].id, 0), mrec["sent_idx"])
            if r_pos < m_pos and rec["unit"].page > 1:
                continue
            if len(_shared_content_terms(rec["text"], mrec["text"])) >= 2 or (
                rec["signals"].get("statistical")
                and re.search(
                    r"\b(?:null[\-\s]hypothesis|p-value|confidence\s+interval)\b", rec["text"], re.I
                )
                and (
                    rec["unit"].page == 1
                    or abs(unit_order.get(rec["unit"].id, 0) - unit_order.get(mrec["unit"].id, 0)) <= 2
                )
            ):
                edge(
                    rec["node"],
                    mrec["node"],
                    "uses_method",
                    rec["unit"],
                    [*rec["anchors"][:1], *mrec["anchors"][:1]],
                    "Statistical result uses the described analysis method",
                    inferred=True,
                )

    # Link standalone experimental claims to their best local experiment when not already linked.
    for rec in active_records:
        if rec["node"].type.value != "experimental_claim":
            continue
        if any(e.source_key == rec["node"].key and e.type.value == "tested_by" for e in edges):
            continue
        if rec["zone"] not in ("observation_or_result", "interpretation_or_limitation"):
            continue
        target_exp = best_local_experiment(rec, performed_exps)
        if target_exp is not None and (
            len(_shared_content_terms(rec["text"], target_exp["text"])) >= 2
            or any(quantities_equivalent(q, eq) for q in rec["quantities"] for eq in target_exp["quantities"])
        ):
            edge(
                rec["node"],
                target_exp["node"],
                "tested_by",
                rec["unit"],
                [*rec["anchors"][:1], *target_exp["anchors"][:1]],
                "Reported experimental claim is tested by the matched local experiment",
                inferred=True,
            )

    return methods_links_count
