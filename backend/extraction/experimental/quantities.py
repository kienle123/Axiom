"""Ligature-safe offset folding, Schwartz-Hearst acronyms, and SI-normalized quantities."""

import math
import re

from ..indices import search_normalize
from .patterns import (
    _ACRONYM_CAND,
    _ACRONYM_STOP,
    _AFFILIATION_OR_META,
    _ASYM_UNCERTAINTY_QTY,
    _BOUND_QTY,
    _CFG,
    _LIGATURE_MAP,
    _PARAM_UNIT_QTY,
    _PVALUE_QTY,
    _SCI_PLAIN_QTY,
    _SCI_UNCERTAINTY_QTY,
    _SHORTHAND_UNCERTAINTY_QTY,
    _SI_UNITS,
    _SIGMA_QTY,
    _TRIALS_QTY,
    _UNCERTAINTY_QTY,
)


def fold_with_map(text: str) -> tuple[str, list[int]]:
    """Fold PDF ligatures and dashes while preserving an exact index map back to `text`."""
    out: list[str] = []
    offsets: list[int] = []
    for idx, ch in enumerate(text):
        rep = _LIGATURE_MAP.get(ch)
        if rep is not None:
            for rch in rep:
                out.append(rch)
                offsets.append(idx)
        else:
            out.append(ch)
            offsets.append(idx)
    offsets.append(len(text))
    return "".join(out), offsets


def map_span(offsets: list[int], start: int, end: int) -> tuple[int, int]:
    """Map a span in folded text back to exact character offsets in the original text."""
    s = max(0, min(start, len(offsets) - 1))
    e = max(s, min(end, len(offsets) - 1))
    return offsets[s], offsets[e]


def _match_schwartz_hearst(short_form: str, candidate_words: list[str]) -> str | None:
    """Classic Schwartz-Hearst backward character alignment with hyphenated-compound support."""
    sf = re.sub(r"[^A-Za-z0-9]", "", short_form).lower()
    if len(sf) < 2 or len(sf) > 8:
        return None
    phrase = " ".join(candidate_words)
    lf = phrase.lower()
    s_idx = len(sf) - 1
    l_idx = len(lf) - 1
    while s_idx >= 0:
        ch = sf[s_idx]
        while l_idx >= 0 and (lf[l_idx] != ch or (s_idx == 0 and l_idx > 0 and lf[l_idx - 1].isalnum())):
            l_idx -= 1
        if l_idx < 0:
            return None
        s_idx -= 1
        l_idx -= 1
    start = l_idx + 1
    while start > 0 and lf[start - 1].isalnum():
        start -= 1
    expansion = phrase[start:].strip(" ,;:-")
    words = [w for w in re.split(r"[\s\-]+", expansion) if w]
    if len(words) < 2 or len(words) > len(sf) + 4:
        return None
    if expansion.lower() == short_form.lower():
        return None
    return expansion


def extract_acronyms(units: list[dict]) -> list[dict]:
    """Extract (acronym -> expansion) pairs across content units via Schwartz-Hearst."""
    entries: list[dict] = []
    seen: set[str] = set()
    for unit in units:
        if unit.get("role") in ("section", "bibliography"):
            continue
        raw = unit.get("text") or ""
        if not raw or _AFFILIATION_OR_META.search(raw[:200]):
            continue
        folded, _ = fold_with_map(raw)
        for match in _ACRONYM_CAND.finditer(folded):
            acr = match.group(1).strip()
            low = acr.lower().rstrip(".")
            if low in _ACRONYM_STOP or acr.isdigit():
                continue
            upper_count = sum(1 for c in acr if c.isupper())
            if upper_count < 2 and "." not in acr:
                continue
            key = search_normalize(acr)
            if not key or key in seen:
                continue
            before = folded[max(0, match.start() - 140) : match.start()]
            boundary = max(before.rfind("."), before.rfind(";"), before.rfind(":"))
            if boundary >= 0:
                before = before[boundary + 1 :]
            words = re.findall(r"[A-Za-z0-9'\-]+", before)
            max_words = min(len(acr) + 5, len(acr) * 2)
            expansion = _match_schwartz_hearst(acr, words[-max_words:])
            if not expansion:
                continue
            seen.add(key)
            entries.append(
                {
                    "acronym": acr,
                    "key": key,
                    "expansion": expansion,
                    "expansion_key": search_normalize(expansion),
                    "unit_id": unit["id"],
                    "role": unit.get("role", "paragraph"),
                    "label": unit.get("label", ""),
                    "page": unit.get("page", 0),
                    "anchors": unit.get("anchors")
                    or (
                        [
                            {"passage_id": p["passage_id"], "quote": p["quote"]}
                            for p in unit.get("parts", [])[:2]
                        ]
                    ),
                }
            )
    return entries


def _unit_to_si(unit: str) -> tuple[str, float]:
    """Map an arbitrary scientific unit string to (dimension, multiplier_to_base)."""
    if not unit:
        return ("dimensionless", 1.0)
    if unit == "MeV":
        return ("energy", 1e6)
    if unit == "M":
        return ("concentration", 1.0)
    if unit == "mM":
        return ("concentration", 1e-3)
    if unit in ("µM", "μM"):
        return ("concentration", 1e-6)
    if unit == "nM":
        return ("concentration", 1e-9)
    low = unit.lower()
    if low in _SI_UNITS:
        return _SI_UNITS[low]
    return (low, 1.0)


def _sig_figs(num_str: str) -> int:
    cleaned = re.sub(r"[^0-9.]", "", num_str).lstrip("0")
    if "." in cleaned:
        digits = cleaned.replace(".", "").lstrip("0")
    else:
        digits = cleaned.rstrip("0")
    return max(1, len(digits))


def _canon_bucket_key(
    kind: str,
    symbol: str,
    base_dim: str,
    base_val: float | None,
    unit_fallback: str = "",
) -> str:
    """Canonical bucket key unifying equivalent SI units and rounding precision."""
    sym_part = f"{symbol.lower()}:" if symbol and len(symbol) <= 6 else ""
    if base_val is None or not math.isfinite(base_val):
        return f"qty:{kind}:{sym_part}{unit_fallback}"
    if base_val == 0.0:
        return f"qty:{base_dim}:{sym_part}0"
    # Round to 2 significant figures for coarse cross-section graph hub matching.
    exp = math.floor(math.log10(abs(base_val)))
    mant = round(base_val / (10**exp), 1)
    return f"qty:{base_dim}:{sym_part}{mant:.1f}e{exp}"


def quantities_equivalent(q1: dict, q2: dict) -> bool:
    """Return True if two extracted quantities represent the same numeric value within rounding tolerance.

    Handles SI unit conversion (1.3 km <-> 1280 m), shorthand uncertainties (2.42(20) <-> 2.42 ± 0.20),
    and bare vs. error-bar mentions (S = 2.42 <-> S = 2.42 ± 0.20).
    """
    v1, v2 = q1.get("base_value"), q2.get("base_value")
    if v1 is None or v2 is None:
        return q1.get("key") == q2.get("key")
    dim1, dim2 = q1.get("base_dim", "dimensionless"), q2.get("base_dim", "dimensionless")
    if dim1 != dim2:
        return False
    s1, s2 = (q1.get("symbol") or "").lower(), (q2.get("symbol") or "").lower()
    if s1 and s2 and s1 != s2:
        return False
    if dim1 == "dimensionless" and not s1 and not s2 and q1.get("kind") != q2.get("kind"):
        return False

    qcfg = _CFG.experimental.quantity

    def rounding_tol(val: float, sf: int) -> float:
        if val == 0.0:
            return 1e-9
        exp = math.floor(math.log10(abs(val)))
        return qcfg.sig_fig_factor * (10 ** (exp - max(sf - 1, 0)))

    tol = max(
        rounding_tol(v1, q1.get("sig_figs", 2)),
        rounding_tol(v2, q2.get("sig_figs", 2)),
        qcfg.relative_tolerance * max(abs(v1), abs(v2)),
    )
    return abs(v1 - v2) <= tol


def _parse_sci_number(val_str: str) -> float | None:
    cleaned = val_str.replace(" ", "").replace("×", "x")
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)(?:[x*]10\^?\{?([-+]?\d+)\}?|[eE]([-+]?\d+))?", cleaned)
    if not m:
        return None
    base = float(m.group(1))
    exp = int(m.group(2) or m.group(3) or 0)
    return base * (10.0**exp)


def extract_quantities(text: str) -> list[dict]:
    """Extract SI-normalized measurements, uncertainties (std/shorthand/asym/sci), stats, params, bounds."""
    folded, _ = fold_with_map(text)
    results: list[dict] = []
    seen_spans: list[tuple[int, int]] = []

    def overlaps(s: int, e: int) -> bool:
        return any(not (e <= a or s >= b) for a, b in seen_spans)

    def add(
        kind: str,
        raw_match: str,
        start: int,
        end: int,
        *,
        symbol: str = "",
        value: str = "",
        uncertainty: str = "",
        unit: str = "",
        numeric_val: float | None = None,
        numeric_err: float | None = None,
        explicit_dim: str = "",
        explicit_key: str = "",
    ) -> None:
        if overlaps(start, end):
            return
        seen_spans.append((start, end))
        if explicit_dim:
            base_dim, scale = explicit_dim, 1.0
        else:
            base_dim, scale = _unit_to_si(unit)
        base_val = (numeric_val * scale) if numeric_val is not None else None
        base_err = (numeric_err * scale) if numeric_err is not None else None
        sf = _sig_figs(value) if value else 2
        canon_key = explicit_key or _canon_bucket_key(kind, symbol, base_dim, base_val, raw_match.lower())
        results.append(
            {
                "kind": kind,
                "raw": raw_match.strip(),
                "key": canon_key,
                "symbol": symbol,
                "value": value,
                "uncertainty": uncertainty,
                "unit": unit,
                "base_dim": base_dim,
                "base_value": base_val,
                "base_error": base_err,
                "sig_figs": sf,
                "start": start,
                "end": end,
            }
        )

    # 1. Scientific notation with uncertainty: (3.2 ± 0.4) × 10^-5 M
    for m in _SCI_UNCERTAINTY_QTY.finditer(folded):
        sym = (m.group("sym") or "").strip()
        val_s, err_s = m.group("val"), m.group("err")
        exp = int(m.group("exp") or m.group("eexp"))
        unit = (m.group("unit") or "").strip()
        scale = 10.0**exp
        add(
            "measurement",
            m.group(0),
            m.start(),
            m.end(),
            symbol=sym,
            value=f"{val_s}e{exp}",
            uncertainty=f"±{err_s}e{exp}",
            unit=unit,
            numeric_val=float(val_s) * scale,
            numeric_err=float(err_s) * scale,
        )

    # 2. Asymmetric uncertainties: 125^{+12}_{-8} µs or 125 +12/-8 µs
    for m in _ASYM_UNCERTAINTY_QTY.finditer(folded):
        sym = (m.group("sym") or "").strip()
        val_s = m.group("val")
        up_s = m.group("up1") or m.group("up2") or m.group("up3")
        dn_s = m.group("dn1") or m.group("dn2") or m.group("dn3")
        unit = (m.group("unit") or "").strip()
        add(
            "measurement",
            m.group(0),
            m.start(),
            m.end(),
            symbol=sym,
            value=val_s,
            uncertainty=f"+{up_s}/-{dn_s}",
            unit=unit,
            numeric_val=float(val_s),
            numeric_err=max(float(up_s), float(dn_s)),
        )

    # 3. Standard symmetric uncertainty: S = 2.42 ± 0.20 or (97.1 ± 0.2)%
    for m in _UNCERTAINTY_QTY.finditer(folded):
        sym = (m.group("sym") or "").strip()
        val_s, err_s = m.group("val"), m.group("err")
        unit = (m.group("unit") or "").strip()
        add(
            "measurement",
            m.group(0),
            m.start(),
            m.end(),
            symbol=sym,
            value=val_s,
            uncertainty=f"±{err_s}",
            unit=unit,
            numeric_val=float(val_s),
            numeric_err=float(err_s),
        )

    # 4. Physics shorthand uncertainty: 2.42(20) or 1.234(5) eV
    for m in _SHORTHAND_UNCERTAINTY_QTY.finditer(folded):
        sym = (m.group("sym") or "").strip()
        val_s, err_digits = m.group("val"), m.group("err")
        unit = (m.group("unit") or "").strip()
        decimals = len(val_s.split(".")[1])
        err_val = int(err_digits) * (10.0 ** (-decimals))
        err_fmt = f"{err_val:.{decimals}f}"
        add(
            "measurement",
            m.group(0),
            m.start(),
            m.end(),
            symbol=sym,
            value=val_s,
            uncertainty=f"±{err_fmt}",
            unit=unit,
            numeric_val=float(val_s),
            numeric_err=err_val,
        )

    # 5. p-values
    for m in _PVALUE_QTY.finditer(folded):
        val_s = re.sub(r"\s+", "", m.group("val"))
        num = _parse_sci_number(val_s)
        add(
            "stat",
            m.group(0),
            m.start(),
            m.end(),
            symbol="p",
            value=val_s,
            numeric_val=num,
            explicit_dim="pvalue",
            explicit_key=f"qty:pvalue:{val_s.lower()}",
        )

    # 6. Sample/trial counts
    for m in _TRIALS_QTY.finditer(folded):
        val_s = m.group("val")
        kind = m.group("kind").lower().rstrip("s")
        add(
            "stat",
            m.group(0),
            m.start(),
            m.end(),
            symbol=m.group("sym") or kind,
            value=val_s,
            unit=kind,
            numeric_val=float(val_s),
            explicit_dim=f"count_{kind}",
            explicit_key=f"qty:count_{kind}:{val_s}",
        )

    # 7. Sigma significance
    for m in _SIGMA_QTY.finditer(folded):
        val_s = m.group("val")
        add(
            "stat",
            m.group(0),
            m.start(),
            m.end(),
            symbol="sigma",
            value=val_s,
            unit="σ",
            numeric_val=float(val_s),
            explicit_dim="sigma",
        )

    # 8. Plain scientific notation
    for m in _SCI_PLAIN_QTY.finditer(folded):
        sym = (m.group("sym") or "").strip()
        val_s = m.group("val")
        exp = int(m.group("exp") or m.group("eexp"))
        unit = (m.group("unit") or "").strip()
        add(
            "parameter",
            m.group(0),
            m.start(),
            m.end(),
            symbol=sym,
            value=f"{val_s}e{exp}",
            unit=unit,
            numeric_val=float(val_s) * (10.0**exp),
        )

    # 9. Symbol = value / inequality bounds (e.g. S = 2.42, S ≤ 2)
    for m in _BOUND_QTY.finditer(folded):
        sym = m.group("sym")
        op = m.group("op")
        if sym.lower() in ("a", "b", "c", "p", "n", "k", "x", "y", "z", "t", "i") and op == "=":
            continue
        val_s = re.sub(r"\s+", "", m.group("val"))
        num = float(val_s) if re.fullmatch(r"-?\d+(?:\.\d+)?", val_s) else None
        q_kind = "measurement" if (op == "=" and "." in val_s and num is not None) else "bound"
        add(
            q_kind,
            m.group(0),
            m.start(),
            m.end(),
            symbol=sym,
            value=val_s,
            numeric_val=num,
            explicit_key="" if q_kind == "measurement" else f"qty:bound:{sym.lower()}{op}{val_s}",
        )

    # 10. Physical parameters with SI/scientific units (e.g. 1.3 km, 1280 m, 4.27 µs)
    for m in _PARAM_UNIT_QTY.finditer(folded):
        val_s = m.group("val")
        unit = m.group("unit")
        if (
            unit in ("m", "s", "g", "A", "V", "W", "K", "T", "h", "M")
            and len(val_s) == 1
            and "." not in val_s
        ):
            continue
        add(
            "parameter",
            m.group(0),
            m.start(),
            m.end(),
            value=val_s,
            unit=unit,
            numeric_val=float(val_s),
        )

    return results


def build_quantity_index(units: list[dict]) -> list[dict]:
    """Index SI-normalized quantitative measurements, stats, and parameters per unit."""
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for unit in units:
        if unit.get("role") in ("section", "bibliography"):
            continue
        text = unit.get("text") or ""
        if not text or _AFFILIATION_OR_META.search(text[:200]):
            continue
        anchors = unit.get("anchors") or [
            {"passage_id": p["passage_id"], "quote": p["quote"]} for p in unit.get("parts", [])[:2]
        ]
        if not anchors:
            continue
        for q in extract_quantities(text):
            if (q["key"], unit["id"]) in seen:
                continue
            seen.add((q["key"], unit["id"]))
            entries.append(
                {
                    "key": q["key"],
                    "raw": q["raw"],
                    "kind": q["kind"],
                    "symbol": q["symbol"],
                    "base_dim": q["base_dim"],
                    "base_value": q["base_value"],
                    "sig_figs": q["sig_figs"],
                    "unit_id": unit["id"],
                    "role": unit.get("role", "paragraph"),
                    "label": unit.get("label", ""),
                    "page": unit.get("page", 0),
                    "anchors": anchors,
                }
            )
    return entries


def format_quantity_fields(quantities: list[dict]) -> tuple[str, str, str]:
    """Build structured (parameters, units, uncertainty) strings for Axiom Knowledge nodes."""
    params = list(dict.fromkeys(q["raw"] for q in quantities if q["kind"] in ("parameter", "stat", "bound")))
    units = list(dict.fromkeys(q["unit"] for q in quantities if q.get("unit")))
    uncertainties = list(
        dict.fromkeys(
            q["raw"]
            for q in quantities
            if (q["kind"] == "measurement" and q.get("uncertainty")) or q.get("base_dim") == "pvalue"
        )
    )
    return (
        "; ".join(params[:8]) or "unknown",
        ", ".join(units[:8]) or "unknown",
        "; ".join(uncertainties[:6]) or "unknown",
    )
