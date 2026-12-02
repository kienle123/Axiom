"""Main orchestrator for domain-general offline experimental extraction (exp-nlp-v2)."""

import re

from ..indices import search_normalize
from .classification import (
    _can_consolidate_claims,
    _section_balanced_select,
    classify_experimental_sentence,
    is_experimental_paper,
)
from .linking import synthesize_experimental_edges
from .patterns import _CFG, _DATA_CAPTION, _SCHEMATIC_CAPTION, _THEORY_STATEMENT, EXPERIMENTAL_VERSION
from .quantities import (
    build_quantity_index,
    extract_acronyms,
    extract_quantities,
    fold_with_map,
    format_quantity_fields,
)
from .references import extract_figure_refs, extract_methods_pointers


def extract_experimental_structure(
    units,
    nlp: dict,
    nodes: list,
    edges: list,
    add_node,
    edge,
    diagnostic,
    node_units: dict,
    profile: str = "auto",
) -> dict:
    """Extract domain-general experimental nodes, consolidated claims, hierarchy, and hardened edges."""
    unit_records = [u.record() for u in units]
    acronyms = extract_acronyms(unit_records)
    quantities_index = build_quantity_index(unit_records)
    active = is_experimental_paper(units, nlp, profile)
    if not active:
        return {
            "active": False,
            "version": EXPERIMENTAL_VERSION,
            "acronyms": acronyms,
            "quantities": quantities_index,
            "figures": 0,
            "methods_links": 0,
            "consolidated_claims": 0,
            "node_tiers": {},
            "experimental_nodes": 0,
            "experimental_edges": 0,
        }

    start_nodes = len(nodes)
    start_edges = len(edges)
    acronym_keys = {a["acronym"] for a in acronyms}
    unit_by_id = {u.id: u for u in units}
    unit_order = {u.id: idx for idx, u in enumerate(units)}
    node_tiers: dict[str, str] = {}

    def enrich_node(node, text: str) -> None:
        if node is None:
            return
        qtys = extract_quantities(text)
        params, units_str, unc = format_quantity_fields(qtys)
        if node.parameters == "unknown" and params != "unknown":
            node.parameters = params
        if node.units == "unknown" and units_str != "unknown":
            node.units = units_str
        if node.uncertainty == "unknown" and unc != "unknown":
            node.uncertainty = unc
        found_acronyms = [acr for acr in acronym_keys if re.search(rf"\b{re.escape(acr)}\b", text)]
        if found_acronyms:
            node.concepts = list(dict.fromkeys([*node.concepts, *found_acronyms]))[:25]

    # 1. Promote Figure and Table captions to empirical hub nodes.
    fig_nodes: dict[tuple[str, str], tuple[object, object]] = {}
    for unit in units:
        if unit.role not in ("figure", "table"):
            continue
        folded, _ = fold_with_map(unit.text)
        is_schematic = bool(_SCHEMATIC_CAPTION.search(folded[:220])) and not bool(
            _DATA_CAPTION.search(folded[:220])
        )
        node_type = "method" if is_schematic else "evidence"
        note = (
            f"[tier:evidence_hub] Experimental {unit.role} {unit.label} caption indexed as a structural "
            f"{'setup/method' if is_schematic else 'empirical evidence'} unit ({EXPERIMENTAL_VERSION})."
        )
        node = add_node(node_type, unit, suffix=f"exp-{unit.role}", notes=note)
        if node is not None:
            enrich_node(node, unit.text)
            fig_nodes[(unit.role, unit.label.lower())] = (node, unit)
            node_tiers[node.key] = "evidence_hub"

    # Link caption-to-caption references (e.g. Fig. 4 cites Figure 3).
    for (kind, label), (f_node, f_unit) in fig_nodes.items():
        for ref in extract_figure_refs(f_unit.text):
            if (ref["kind"], ref["label"]) == (kind, label):
                continue
            target_pair = fig_nodes.get((ref["kind"], ref["label"]))
            if not target_pair:
                continue
            t_node, _ = target_pair
            if t_node.type.value == "method":
                edge(
                    f_node,
                    t_node,
                    "uses_method",
                    f_unit,
                    f_unit.anchors()[:2],
                    f"Caption of {kind.title()} {label} explicitly references setup/method {ref['raw']}",
                )
            else:
                edge(
                    t_node,
                    f_node,
                    "supports",
                    f_unit,
                    f_unit.anchors()[:2],
                    f"Caption of {kind.title()} {label} explicitly builds on data in {ref['raw']}",
                )

    existing_quotes = {search_normalize(n.original_statement) for n in nodes}

    # 2. Score candidate experimental sentences across content paragraphs.
    raw_records: list[dict] = []
    for unit in units:
        if unit.role != "paragraph":
            continue
        if re.search(r"\b(?:acknowledg|references|bibliography)\b", unit.section, re.I):
            continue
        unit_sents = nlp.get(unit.id, [])
        for sent_idx, sentence in enumerate(unit_sents):
            text = sentence["text"].strip()
            if len(text) < 35 or text[0].islower():
                continue
            norm_text = search_normalize(text)
            if any(
                norm_text == q or (len(norm_text) > 40 and norm_text in q) or (len(q) > 40 and q in norm_text)
                for q in existing_quotes
            ):
                matched_existing_list = [
                    n
                    for n in nodes
                    if search_normalize(n.original_statement) in norm_text
                    or norm_text in search_normalize(n.original_statement)
                ]
                for matched_existing in matched_existing_list:
                    zone, _, sigs = classify_experimental_sentence(text, unit.section)
                    rec = {
                        "node": matched_existing,
                        "node_type": matched_existing.type.value,
                        "unit": unit,
                        "sent_idx": sent_idx,
                        "unit_sent_count": len(unit_sents),
                        "sentence": sentence,
                        "text": text,
                        "zone": zone,
                        "signals": sigs,
                        "anchors": unit.anchors(sentence["start"], sentence["end"])
                        or matched_existing.anchors,
                        "fig_refs": extract_figure_refs(text),
                        "methods_refs": extract_methods_pointers(text),
                        "quantities": extract_quantities(text),
                    }
                    enrich_node(matched_existing, text)
                    node_tiers.setdefault(matched_existing.key, "headline")
                    raw_records.append(rec)
                continue

            if sentence.get("future"):
                continue
            zone, score, sigs = classify_experimental_sentence(text, unit.section)
            if (
                zone in ("background", "future_or_prospect")
                or score < _CFG.experimental.zoning.min_selection_score
            ):
                continue

            folded, _ = fold_with_map(text)
            if (
                sigs.get("previous_work")
                and not sigs.get("has_meas")
                and not re.search(r"\b(?:we|our)\b", folded, re.I)
            ):
                continue

            # Map epistemic zone -> Axiom NodeType (domain-general).
            if re.search(r"\bwe\s+(?:perform|conduct|carry\s+out)\b", folded, re.I) and not re.search(
                r"\b(?:find|obtain|observe|yields?)\b", folded, re.I
            ):
                node_type = "experiment"
            elif re.search(
                r"^\s*(?:Here\s+we\s+report|Our\s+observation\s+of|We\s+(?:find|obtain|observe))\b",
                folded,
                re.I,
            ):
                node_type = "experimental_claim"
            elif re.search(r"^\s*(?:The\s+)?[\w\-\s]{0,25}assumption\b", folded, re.I) and not sigs.get(
                "has_meas"
            ):
                node_type = "assumption"
            elif _THEORY_STATEMENT.search(folded) and not re.search(
                r"\b(?:we\s+(?:find|obtain|observe|report)|observed\s+data)\b", folded, re.I
            ):
                node_type = "model"
            elif zone == "hypothesis_or_bound":
                node_type = (
                    "model"
                    if re.search(r"\b(?:theory|model|inequality|bound|limit|law|baseline)\b", folded, re.I)
                    else "hypothesis"
                )
            elif zone == "apparatus_or_method":
                node_type = "method"
            elif zone == "statistical_analysis":
                if sigs.get("has_meas") and re.search(
                    r"\b(?:rejected|p-value|find|obtain|observ(?:e|ed)|measur(?:e|ed)|achiev(?:e|ed))\b",
                    folded,
                    re.I,
                ):
                    node_type = "experimental_claim"
                elif sigs.get("assumption") and not re.search(
                    r"\b(?:our\s+[\w\s]{0,15}analysis)\b", folded, re.I
                ):
                    node_type = "assumption"
                else:
                    node_type = "method"
            elif zone == "control_or_check":
                if sigs.get("has_meas") and re.search(
                    r"\b(?:fidelity|visibility|coherence|accuracy|errors?|achieves?|yields?)\b", folded, re.I
                ):
                    node_type = "experimental_claim"
                elif re.search(
                    r"\b(?:we\s+(?:first\s+)?characteri[sz]e|we\s+(?:then\s+)?(?:estimate|run|perform)|"
                    r"control\s+experiment|ablation\s+study)\b",
                    folded,
                    re.I,
                ):
                    node_type = "experiment"
                elif sigs.get("assumption") and not re.search(
                    r"\b(?:implement|employ|scheme|we\s+|our\s+)\b", folded, re.I
                ):
                    node_type = "assumption"
                else:
                    node_type = "method"
            elif zone == "observation_or_result":
                if (
                    sigs.get("assumption")
                    and not sigs.get("has_meas")
                    and not re.search(r"\b(?:we|our)\b", folded, re.I)
                ):
                    node_type = "assumption"
                elif (
                    not sigs.get("has_meas")
                    and not sigs.get("has_fig_ref")
                    and not re.search(r"\b(?:we|our)\b", folded, re.I)
                ):
                    # Passive protocol/thought-experiment descriptions without measurements or first-person voice.
                    node_type = "method"
                else:
                    node_type = "experimental_claim"
            else:  # interpretation_or_limitation
                if sigs.get("assumption") and re.search(
                    r"\b(?:accept\s+that|extra\s+assumptions?|cannot\s+exclude)\b", folded, re.I
                ):
                    node_type = "assumption"
                else:
                    node_type = "experimental_claim"

            if (
                sentence.get("negated")
                and node_type not in ("assumption", "model")
                and not (sigs.get("contradicts") or sigs.get("control") or sigs.get("statistical"))
            ):
                continue

            evidence = unit.anchors(sentence["start"], sentence["end"])
            if not evidence:
                continue

            # Absorb orphaned parenthetical / short demonstrative fragments into the immediately
            # preceding adjacent record rather than emitting context-less standalone nodes.
            is_fragment = text.startswith("(") or (
                sigs.get("demo_coref") and len(text) < 75 and not sigs.get("contradicts")
            )
            if (
                is_fragment
                and raw_records
                and raw_records[-1]["unit"].id == unit.id
                and sent_idx - raw_records[-1]["sent_idx"] == 1
            ):
                prev_rec = raw_records[-1]
                prev_rec["anchors"] = [*prev_rec["anchors"], *evidence]
                prev_rec["fig_refs"] = [*prev_rec["fig_refs"], *extract_figure_refs(text)]
                prev_rec["methods_refs"] = [*prev_rec["methods_refs"], *extract_methods_pointers(text)]
                prev_rec["quantities"] = [*prev_rec["quantities"], *extract_quantities(text)]
                prev_rec["text"] = f"{prev_rec['text']} {text}"
                if not prev_rec.get("pending") and prev_rec.get("node") is not None:
                    enrich_node(prev_rec["node"], text)
                continue

            raw_records.append(
                {
                    "pending": True,
                    "score": score,
                    "node_type": node_type,
                    "unit": unit,
                    "sent_idx": sent_idx,
                    "unit_sent_count": len(unit_sents),
                    "sentence": sentence,
                    "text": text,
                    "zone": zone,
                    "signals": sigs,
                    "anchors": evidence,
                    "fig_refs": extract_figure_refs(text),
                    "methods_refs": extract_methods_pointers(text),
                    "quantities": extract_quantities(text),
                }
            )

    # 3. Section-balanced selection (preventing early sections from starving Methods or later experiments).
    pending = [r for r in raw_records if r.get("pending")]
    chosen_pending = _section_balanced_select(pending)
    chosen_ids = {id(r) for r in chosen_pending}
    kept_records = [r for r in raw_records if not r.get("pending") or id(r) in chosen_ids]

    # 4. Consolidate duplicate findings across Abstract / Results / Discussion into canonical claims
    #    with multi-passage Anchors.
    clusters: list[list[dict]] = []
    for rec in kept_records:
        if not rec.get("pending"):
            clusters.append([rec])
            continue
        merged = False
        for cluster in clusters:
            rep = cluster[0]
            if rep.get("pending") and _can_consolidate_claims(rep, rec):
                cluster.append(rec)
                merged = True
                break
        if not merged:
            clusters.append([rec])

    consolidated_count = sum(len(c) - 1 for c in clusters if len(c) > 1)
    active_records: list[dict] = []

    for cluster in clusters:
        if not cluster[0].get("pending"):
            active_records.append(cluster[0])
            continue

        # Pick the strongest canonical representative: prefer non-demonstrative Results/body sentence
        # with measurements/figures over bare Abstract/Discussion summary.
        def rep_score(r: dict) -> tuple:
            sec_low = (r["unit"].section or "").lower()
            in_results = 1 if "result" in sec_low else 0
            in_abstract = 1 if ("abstract" in sec_low or r["unit"].page == 1) else 0
            not_demo = 0 if r["signals"].get("demo_coref") else 1
            has_unc = 1 if any(q.get("uncertainty") for q in r["quantities"]) else 0
            return (
                not_demo,
                in_results,
                has_unc,
                len(r["fig_refs"]),
                -in_abstract,
                r["score"],
                len(r["text"]),
            )

        canonical_rec = max(cluster, key=rep_score)
        merged_anchors = []
        seen_anchor_keys: set[tuple[str, str]] = set()
        for member in [canonical_rec, *[m for m in cluster if m is not canonical_rec]]:
            for a in member["anchors"]:
                akey = (a.passage_id, a.quote)
                if akey not in seen_anchor_keys:
                    seen_anchor_keys.add(akey)
                    merged_anchors.append(a)

        # Assign claim hierarchy tier (headline vs. supporting).
        if canonical_rec["node_type"] in ("experiment", "model"):
            tier = "headline"
        elif canonical_rec["node_type"] == "experimental_claim" and (
            len(cluster) > 1
            or canonical_rec["signals"].get("contradicts")
            or canonical_rec["signals"].get("statistical")
            or canonical_rec["zone"] == "interpretation_or_limitation"
            or (canonical_rec["signals"].get("has_meas") and canonical_rec["zone"] != "control_or_check")
        ):
            tier = "headline"
        else:
            tier = "supporting"

        note = (
            f"[tier:{tier}] Experimental rhetorical-zone proposal ({canonical_rec['zone']}, "
            f"{EXPERIMENTAL_VERSION}); offline heuristic without scientific validation."
        )
        if len(cluster) > 1:
            note += f" Consolidated from {len(cluster)} corroborating passages across the paper."
        if canonical_rec.get("methods_refs"):
            refs_str = ", ".join(m["raw"] for m in canonical_rec["methods_refs"][:3])
            note += f" References {refs_str}."

        node = add_node(
            canonical_rec["node_type"],
            canonical_rec["unit"],
            text=canonical_rec["text"],
            anchors=merged_anchors[:20],
            suffix=f"exp-{canonical_rec['zone']}-{canonical_rec['sentence']['start']}",
            notes=note,
        )
        if node is None:
            continue
        node_tiers[node.key] = tier
        for member in cluster:
            enrich_node(node, member["text"])
            member["node"] = node
            member.pop("pending", None)
            active_records.append(member)
            existing_quotes.add(search_normalize(member["text"]))

    active_records.sort(key=lambda r: (unit_order.get(r["unit"].id, 0), r["sent_idx"]))

    methods_links_count = synthesize_experimental_edges(
        unit_records=unit_records,
        unit_by_id=unit_by_id,
        unit_order=unit_order,
        acronym_keys=acronym_keys,
        fig_nodes=fig_nodes,
        active_records=active_records,
        node_tiers=node_tiers,
        edges=edges,
        add_node=add_node,
        edge=edge,
        enrich_node=enrich_node,
    )

    return {
        "active": True,
        "version": EXPERIMENTAL_VERSION,
        "acronyms": acronyms,
        "quantities": quantities_index,
        "figures": len(fig_nodes),
        "methods_links": methods_links_count,
        "consolidated_claims": consolidated_count,
        "node_tiers": node_tiers,
        "experimental_nodes": len(nodes) - start_nodes,
        "experimental_edges": len(edges) - start_edges,
    }
