"""Figure, subfigure, table, and Methods/Supplementary pointer resolution."""

import re

from ..indices import search_normalize, search_tokens
from .patterns import _FIG_REF, _METHODS_REF, _SUBFIGURE_PANEL
from .quantities import fold_with_map


def extract_figure_refs(text: str) -> list[dict]:
    """Extract normalized figure/subfigure and table references from prose or captions."""
    folded, _ = fold_with_map(text)
    refs: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for m in _FIG_REF.finditer(folded):
        prefix = (m.group("prefix") or "").strip().lower()
        kind = "table" if m.group("kind").lower().startswith("tab") else "figure"
        num = m.group("num").upper()
        if "extended" in prefix and not num.startswith("ED"):
            num = f"ED{num}"
        elif "supplementary" in prefix and not num.startswith("S"):
            num = f"S{num}"
        panels_raw = m.group("panels") or ""
        panels = re.findall(r"[a-z]", panels_raw.lower()) if panels_raw else [""]
        for panel in panels:
            token = (kind, num.lower(), panel)
            if token in seen:
                continue
            seen.add(token)
            refs.append(
                {
                    "kind": kind,
                    "label": num.lower(),
                    "panel": panel,
                    "raw": m.group(0),
                    "start": m.start(),
                    "end": m.end(),
                }
            )
    return refs


def extract_methods_pointers(text: str) -> list[dict]:
    """Extract parenthetical (see Methods / Supplementary Information) pointers."""
    folded, _ = fold_with_map(text)
    out: list[dict] = []
    for m in _METHODS_REF.finditer(folded):
        out.append(
            {
                "target": m.group("target").strip().lower(),
                "subsection": (m.group("subsec") or "").strip(),
                "section": (m.group("sec") or "").strip(),
                "raw": m.group(0),
                "start": m.start(),
                "end": m.end(),
            }
        )
    return out


def resolve_methods_pointer(pointer: dict, units: list[dict], source_text: str = "") -> dict | None:
    """Resolve a (see Methods / Supplementary) pointer to its target Methods/Supplementary unit."""
    target_kind = pointer.get("target", "").lower()
    subsec = search_normalize(pointer.get("subsection") or "")
    sec_num = (pointer.get("section") or "").lower()

    is_methods = "method" in target_kind or "extended" in target_kind
    is_supp = "supplement" in target_kind

    content_units = [u for u in units if u.get("role") not in ("section", "bibliography")]
    # Identify candidate units living inside Methods / Extended Data / Supplementary / Appendix scope.
    candidates: list[dict] = []
    for u in content_units:
        scope = (u.get("scope") or "").lower()
        sec = (u.get("section") or "").lower()
        if is_methods and (scope == "methods" or "method" in sec or "extended data" in sec):
            candidates.append(u)
        elif is_supp and (scope in ("appendix", "supplementary") or "supplement" in sec or "appendix" in sec):
            candidates.append(u)
    if not candidates:
        return None

    # 1. Exact/fuzzy match on named subsection (e.g. "see 'Statistical analysis' in Methods").
    if subsec:
        sub_tokens = {t for t in search_tokens(subsec) if len(t) >= 3}
        best: tuple[float, dict | None] = (0.0, None)
        for u in candidates:
            sec_norm = search_normalize(u.get("section") or "")
            head_norm = search_normalize((u.get("text") or "")[:240])
            score = 0.0
            if subsec in sec_norm or subsec in head_norm:
                score = 3.0
            elif sub_tokens:
                u_toks = set(search_tokens(sec_norm + " " + head_norm))
                overlap = len(sub_tokens & u_toks) / len(sub_tokens)
                if overlap >= 0.5:
                    score = 1.5 * overlap
            if score > best[0]:
                best = (score, u)
        if best[1] is not None:
            return best[1]

    # 2. Match numbered section inside Supplementary/Methods.
    if sec_num:
        for u in candidates:
            sec = (u.get("section") or "").lower()
            if re.search(rf"\b(?:section|sec\.?|note|s)?\s*{re.escape(sec_num)}\b", sec):
                return u

    # 3. Lexical match against source sentence if multiple Methods units exist; fallback to first Methods unit.
    if source_text and len(candidates) > 1:
        src_toks = {t for t in search_tokens(source_text) if len(t) >= 4}
        best_lex: tuple[int, dict | None] = (0, None)
        for u in candidates:
            u_toks = set(search_tokens((u.get("text") or "")[:900]))
            hits = len(src_toks & u_toks)
            if hits > best_lex[0]:
                best_lex = (hits, u)
        if best_lex[1] is not None and best_lex[0] >= 2:
            return best_lex[1]
    return candidates[0]


def subfigure_span(caption_text: str, panel: str) -> tuple[int, int] | None:
    """Locate the (a)/(b)/(c) subfigure span inside a figure caption."""
    if not panel:
        return None
    matches = list(_SUBFIGURE_PANEL.finditer(caption_text))
    for idx, m in enumerate(matches):
        if m.group(1).lower() == panel.lower():
            start = m.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(caption_text)
            return start, end
    return None
