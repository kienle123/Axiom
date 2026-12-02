"""Epistemic sentence zoning, paper gating, clause binding, consolidation, and selection."""

import re
from collections import defaultdict

from ..indices import search_tokens
from ..local_nlp import engine as spacy_engine
from .patterns import (
    _AFFILIATION_OR_META,
    _APPARATUS_METHOD_CUE,
    _ASSUMPTION_CUE,
    _AUTHOR_LINE,
    _CFG,
    _CONTRADICTS_CUE,
    _CONTRAST_CONJ,
    _CONTRAST_VERBS,
    _CONTROL_CHECK_CUE,
    _DATA_CAPTION,
    _DEMO_COREF,
    _EXPERIMENTAL_SECTION,
    _HYPOTHESIS_BOUND_CUE,
    _HYPOTHETICAL_OR_FUTURE,
    _INTERPRETATION_CUE,
    _OBSERVATION_CUE,
    _PREVIOUS_WORK_ONLY,
    _SHARED_TERM_STOP,
    _STATISTICAL_CUE,
    _SUPPORT_VERBS,
    _SUPPORTS_THEORY_CUE,
)
from .quantities import extract_quantities, fold_with_map, quantities_equivalent
from .references import extract_figure_refs


def classify_experimental_sentence(text: str, section: str = "") -> tuple[str, float, dict[str, bool]]:
    """Classify an experimental sentence into its epistemic/rhetorical zone (domain-agnostic)."""
    zcfg = _CFG.experimental.zoning
    zw = zcfg.weights
    zb = zcfg.section_bonuses
    folded, _ = fold_with_map(text)
    if (
        len(folded) < zcfg.min_sentence_length
        or _AFFILIATION_OR_META.search(folded)
        or _AUTHOR_LINE.search(folded[:90])
    ):
        return "background", 0.0, {}
    if _HYPOTHETICAL_OR_FUTURE.search(folded):
        return "future_or_prospect", 0.0, {"future": True}

    quantities = extract_quantities(folded)
    fig_refs = extract_figure_refs(folded)
    has_qty = bool(quantities)
    has_meas = any(q["kind"] in ("measurement", "stat") for q in quantities)
    has_bound = any(q["kind"] == "bound" for q in quantities)

    signals = {
        "has_qty": has_qty,
        "has_meas": has_meas,
        "has_fig_ref": bool(fig_refs),
        "contradicts": bool(_CONTRADICTS_CUE.search(folded)),
        "supports_theory": bool(_SUPPORTS_THEORY_CUE.search(folded)),
        "control": bool(_CONTROL_CHECK_CUE.search(folded)),
        "statistical": bool(_STATISTICAL_CUE.search(folded)),
        "assumption": bool(_ASSUMPTION_CUE.search(folded)),
        "demo_coref": bool(_DEMO_COREF.match(folded.strip())),
        "previous_work": bool(_PREVIOUS_WORK_ONLY.search(folded)),
    }

    scores: dict[str, float] = {
        "hypothesis_or_bound": 0.0,
        "apparatus_or_method": 0.0,
        "control_or_check": 0.0,
        "statistical_analysis": 0.0,
        "observation_or_result": 0.0,
        "interpretation_or_limitation": 0.0,
    }
    if _HYPOTHESIS_BOUND_CUE.search(folded):
        scores["hypothesis_or_bound"] += zw.hypothesis_cue
    if has_bound and re.search(r"\b(?:predicts?|holds?|inequality|bound|limit)\b", folded, re.I):
        scores["hypothesis_or_bound"] += zw.hypothesis_bound

    if _APPARATUS_METHOD_CUE.search(folded):
        scores["apparatus_or_method"] += zw.apparatus_cue
    if any(q["kind"] == "parameter" for q in quantities):
        scores["apparatus_or_method"] += zw.apparatus_parameter

    if signals["control"]:
        scores["control_or_check"] += zw.control_cue
    if signals["statistical"]:
        scores["statistical_analysis"] += zw.statistical_cue
    if _OBSERVATION_CUE.search(folded):
        scores["observation_or_result"] += zw.observation_cue
    if has_meas:
        scores["observation_or_result"] += zw.observation_measurement
    if fig_refs:
        scores["observation_or_result"] += zw.observation_figure_ref
    if _INTERPRETATION_CUE.search(folded):
        scores["interpretation_or_limitation"] += zw.interpretation_cue
    if signals["contradicts"]:
        scores["interpretation_or_limitation"] += zw.interpretation_contradicts

    sec_low = (section or "").lower()
    if "method" in sec_low or "setup" in sec_low or "material" in sec_low:
        scores["apparatus_or_method"] += zb.methods_apparatus
        scores["statistical_analysis"] += zb.methods_statistical
    elif "result" in sec_low:
        scores["observation_or_result"] += zb.results_observation
    elif "discussion" in sec_low or "conclusion" in sec_low:
        scores["interpretation_or_limitation"] += zb.discussion_interpretation

    if signals["previous_work"] and not has_meas and not re.search(r"\b(?:we|our)\b", folded, re.I):
        for k in scores:
            if k != "hypothesis_or_bound":
                scores[k] *= zcfg.previous_work_damping

    best_zone, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score < zcfg.min_zone_score:
        return "background", best_score, signals
    return best_zone, round(best_score, 3), signals


def is_experimental_paper(units, nlp: dict, profile: str = "auto") -> bool:
    """Detect experimental or mixed theory+experiment papers while excluding prose-only theory papers.

    - Supports mixed theory+experiment papers even when >= 3 formal theorems/proofs exist.
    - Rejects prose-style theory papers that contain schematic figures without empirical signals.
    """
    if profile in ("experimental", "mixed"):
        return True
    if profile == "proof":
        return False

    data_figures = 0
    meas_hits = 0
    exp_proc_hits = 0
    exp_section_hits = 0

    for u in units:
        if u.role == "bibliography":
            continue
        if u.role == "section":
            if _EXPERIMENTAL_SECTION.search(u.text):
                exp_section_hits += 1
            continue
        folded, _ = fold_with_map(u.text)
        qtys = extract_quantities(folded)
        has_meas = any(q["kind"] in ("measurement", "stat") for q in qtys)
        if u.role in ("figure", "table"):
            if _DATA_CAPTION.search(folded) or has_meas:
                data_figures += 1
            continue
        if u.role in ("theorem", "lemma", "proposition", "corollary", "proof"):
            continue
        if has_meas:
            meas_hits += 1
        if (
            _CONTROL_CHECK_CUE.search(folded)
            or _STATISTICAL_CUE.search(folded)
            or re.search(
                r"\bwe\s+(?:perform|conduct|carry\s+out|measure|record|train|evaluate)\b", folded, re.I
            )
        ):
            exp_proc_hits += 1

    # Require concrete empirical signals (measurements, data figures, experimental sections/procedures),
    # never triggering on schematic figures alone.
    gate = _CFG.experimental.gating
    if meas_hits >= gate.min_measurements_with_context and (
        data_figures >= gate.min_data_figures_with_measurements
        or exp_proc_hits >= gate.min_proc_hits_with_measurements
        or exp_section_hits >= 1
    ):
        return True
    if data_figures >= gate.min_data_figures_alone and exp_proc_hits >= gate.min_proc_hits_with_figures:
        return True
    if exp_section_hits >= 1 and (meas_hits >= 1 or exp_proc_hits >= gate.min_proc_hits_with_section):
        return True
    return False


def _shared_content_terms(text_a: str, text_b: str) -> set[str]:
    ta = {t for t in search_tokens(text_a) if len(t) >= 4 and t not in _SHARED_TERM_STOP}
    tb = {t for t in search_tokens(text_b) if len(t) >= 4 and t not in _SHARED_TERM_STOP}
    return ta & tb


def _token_jaccard(text_a: str, text_b: str) -> float:
    ta = {t for t in search_tokens(text_a) if len(t) >= 4}
    tb = {t for t in search_tokens(text_b) if len(t) >= 4}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def extract_clause_relations(text: str) -> list[tuple[str, str]]:
    """Use the loaded spaCy dependency parse to bind contradicts/supports verbs to their object clauses.

    Prevents pairwise cross-product false links on comparative sentences such as:
    'Our measurement rules out Model A while agreeing with Model B.'
    Returns a list of (relation_type, bound_object_clause_text).
    """
    folded, _ = fold_with_map(text)
    if not (_CONTRADICTS_CUE.search(folded) or _SUPPORTS_THEORY_CUE.search(folded)):
        return []
    nlp, _, _ = spacy_engine()
    doc = nlp(folded[:1200])
    bindings: list[tuple[str, str]] = []

    def collect_object_clause(head_tok) -> str:
        """Walk the direct object / prepositional complement subtree without crossing contrast clauses."""
        tokens = []
        queue = []
        for child in head_tok.children:
            if child.dep_ in ("dobj", "obj", "attr", "oprd", "prep", "acomp", "xcomp", "ccomp"):
                if child.lower_ in _CONTRAST_CONJ:
                    continue
                queue.append(child)
        visited: set[int] = set()
        while queue:
            tok = queue.pop(0)
            if tok.i in visited:
                continue
            visited.add(tok.i)
            tokens.append(tok)
            for sub in tok.children:
                if sub.lower_ in _CONTRAST_CONJ:
                    continue
                # Do not cross into a sibling contrasting verb clause.
                if (
                    sub.dep_ in ("advcl", "conj")
                    and sub.pos_ == "VERB"
                    and (
                        sub.lemma_.lower() in _CONTRAST_VERBS | _SUPPORT_VERBS
                        or any(c.lower_ in _CONTRAST_CONJ for c in sub.children)
                    )
                ):
                    continue
                queue.append(sub)
        tokens.sort(key=lambda t: t.i)
        if not tokens:
            return ""
        # Preserve original spacing and hyphenation (e.g. "Model-A", "Scaling-Law-B").
        return "".join(
            t.text_with_ws if idx + 1 < len(tokens) and tokens[idx + 1].i == t.i + 1 else f"{t.text} "
            for idx, t in enumerate(tokens)
        ).strip(" .,:;")

    for tok in doc:
        lem = tok.lemma_.lower()
        if tok.pos_ == "VERB" and lem in _CONTRAST_VERBS:
            clause = collect_object_clause(tok)
            if clause:
                bindings.append(("contradicts", clause))
        elif tok.pos_ == "VERB" and lem in _SUPPORT_VERBS:
            clause = collect_object_clause(tok)
            if clause:
                bindings.append(("supports", clause))
        elif tok.lower_ in ("consistent", "incompatible"):
            rel = "supports" if tok.lower_ == "consistent" else "contradicts"
            clause = collect_object_clause(tok)
            if clause:
                bindings.append((rel, clause))
        elif tok.lower_ in ("violation", "rejection", "agreement") and tok.pos_ == "NOUN":
            rel = "supports" if tok.lower_ == "agreement" else "contradicts"
            clause = collect_object_clause(tok)
            if clause:
                bindings.append((rel, clause))

    return bindings


def _can_consolidate_claims(a: dict, b: dict) -> bool:
    """Check whether two experimental_claim candidates report the same finding across sections."""
    if a["node_type"] != "experimental_claim" or b["node_type"] != "experimental_claim":
        return False
    # Only consolidate across distinct sentences/units (Abstract/Results/Discussion restatements).
    if a["unit"].id == b["unit"].id and a["sent_idx"] == b["sent_idx"]:
        return False
    # 1. Shared distinctive measurement/stat quantity + topical overlap.
    q_match = False
    for qa in a["quantities"]:
        if qa["kind"] not in ("measurement", "stat"):
            continue
        for qb in b["quantities"]:
            if qb["kind"] not in ("measurement", "stat"):
                continue
            if quantities_equivalent(qa, qb):
                q_match = True
                break
        if q_match:
            break
    ccfg = _CFG.experimental.consolidation
    if q_match and (
        len(_shared_content_terms(a["text"], b["text"])) >= ccfg.quantity_min_shared_terms
        or _token_jaccard(a["text"], b["text"]) >= ccfg.quantity_min_jaccard
    ):
        return True
    # 2. High lexical similarity OR shared refutation target across Abstract/Results/Discussion.
    if a["unit"].id != b["unit"].id and _token_jaccard(a["text"], b["text"]) >= ccfg.cross_unit_min_jaccard:
        return True
    if (
        a["unit"].id != b["unit"].id
        and a["signals"].get("contradicts")
        and b["signals"].get("contradicts")
        and len(_shared_content_terms(a["text"], b["text"])) >= ccfg.contradiction_min_shared_terms
    ):
        return True
    return False


def _section_balanced_select(pending: list[dict], max_total: int | None = None) -> list[dict]:
    """Select top-scoring candidates with round-robin section balance so Methods/later experiments aren't starved."""
    sel_cfg = _CFG.experimental.selection
    cap = sel_cfg.max_total_nodes if max_total is None else max_total
    if len(pending) <= cap:
        return pending
    buckets: dict[str, list[dict]] = defaultdict(list)
    for rec in pending:
        sec_key = (rec["unit"].section or "").strip().lower() or f"page_band_{rec['unit'].page // 3}"
        buckets[sec_key].append(rec)

    def rank_key(r: dict) -> tuple:
        bonus = (
            (sel_cfg.bonus_figure_ref if r["fig_refs"] else 0.0)
            + (
                sel_cfg.bonus_measurement
                if any(q["kind"] in ("measurement", "stat") for q in r["quantities"])
                else 0.0
            )
            + (sel_cfg.bonus_methods_ref if r.get("methods_refs") else 0.0)
        )
        return (-(r["score"] + bonus), r["unit"].page, r["sent_idx"])

    for sec_key in buckets:
        buckets[sec_key].sort(key=rank_key)

    # Order section buckets by earliest appearance in the paper, then round-robin pick.
    ordered_keys = sorted(buckets, key=lambda k: min(r["unit"].page for r in buckets[k]))
    chosen: list[dict] = []
    cursors = {k: 0 for k in ordered_keys}
    while len(chosen) < cap:
        progressed = False
        for k in ordered_keys:
            idx = cursors[k]
            if idx < len(buckets[k]):
                chosen.append(buckets[k][idx])
                cursors[k] = idx + 1
                progressed = True
                if len(chosen) >= cap:
                    break
        if not progressed:
            break
    return chosen


def _demo_np_overlaps(rec_text: str, prev_text: str) -> bool:
    """Verify whether a demonstrative NP head or content term overlaps with the preceding sentence."""
    folded, _ = fold_with_map(rec_text.strip())
    m = _DEMO_COREF.match(folded)
    if not m:
        return False
    np_part = m.group("np1") or m.group("np2") or m.group("np3") or m.group("np4") or ""
    np_toks = {t for t in search_tokens(np_part) if len(t) >= 4}
    prev_toks = set(search_tokens(prev_text))
    if np_toks & prev_toks:
        return True
    return len(_shared_content_terms(rec_text, prev_text)) >= 1
