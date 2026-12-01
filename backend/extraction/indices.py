"""Deterministic search-only normalization, named-result alias index, and definition glossary."""

import re
import unicodedata

from ..core.config import get_config as get_core_config
from .chunking import LABEL, Unit

_STOP_WORDS = frozenset(get_core_config().stopwords.base)

INDICES_VERSION = "offline-indices-v4"

_LIGATURES = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "ft",
        "\ufb06": "st",
    }
)
_DASHES = re.compile(r"(?:---|--|[\u2010-\u2015\u2212])")
_COMBINING = re.compile(r"[\u0300-\u036f]")

_PARENTHETICAL_TITLE = re.compile(
    rf"^(?:Theorem|Lemma|Proposition|Corollary|Claim|Definition|Assumption|Conjecture)\s+{LABEL}\s*\(([^()]{{3,80}})\)",
    re.I,
)
_APPOSITIVE_ALIAS = re.compile(
    r"\b(?:known as|called|termed|referred to as)\s+(?:the\s+)?"
    r"([A-Z][A-Za-z0-9\u00C0-\u024F'–—-]{2,}(?:\s+[A-Za-z0-9\u00C0-\u024F'–—-]{2,}){0,5})"
    r"(?:\s+(?:theorem|lemma|conjecture|inequality|bound|criterion|principle|transition|property))?\b"
)
_THE_NAMED_RESULT = re.compile(
    r"\bthe\s+([A-Z][A-Za-z0-9\u00C0-\u024F'–—-]{2,}(?:[–—\-\s]+[A-Z][A-Za-z0-9\u00C0-\u024F'–—-]{2,}){0,4})\s+"
    r"(?:theorem|lemma|conjecture|inequality|bound|criterion|principle|transition)\b"
)

_DEFINITIONAL_PATTERNS = (
    re.compile(
        rf"^(?:Definition|Assumption)\s+{LABEL}\s*\(([^()]{{2,70}})\)",
        re.I,
    ),
    re.compile(
        r"\bwe\s+define\s+(?:the\s+)?([A-Za-z0-9\u00C0-\u024F_$\\^'-]{2,}(?:\s+[A-Za-z0-9\u00C0-\u024F_$\\^'-]{1,}){0,5}?)\s+(?:as|to be)\b",
        re.I,
    ),
    re.compile(
        r"\bdenote\s+by\s+([A-Za-z0-9\u00C0-\u024F_$\\^'-]{1,}(?:\s+[A-Za-z0-9\u00C0-\u024F_$\\^'-]{1,}){0,4}?)(?=[,.;]|\s+the\b)",
        re.I,
    ),
    re.compile(
        r"\blet\s+([A-Za-z][A-Za-z0-9_'\-]{0,30}(?:\s+[a-z][a-z0-9\-]{1,}){0,3})\s+(?:be|denote)\s+(?:a|an|the)\b",
        re.I,
    ),
    re.compile(
        r"\b([A-Za-z][A-Za-z0-9\u00C0-\u024F\-]{2,}(?:\s+[A-Za-z0-9\u00C0-\u024F\-]{2,}){0,4})\s+is\s+(?:called|defined as|referred to as)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:is|are)\s+(?:called|referred to as)\s+(?:the\s+)?([A-Za-z][A-Za-z0-9\u00C0-\u024F\-]{2,}(?:\s+[A-Za-z0-9\u00C0-\u024F\-]{2,}){0,4})(?=[,.;]|\s*$)",
        re.I,
    ),
    re.compile(
        r"\bwe\s+assume\s+throughout\s+(?:that\s+)?(?:the\s+)?([A-Za-z][A-Za-z0-9\u00C0-\u024F\-]{2,}(?:\s+[A-Za-z0-9\u00C0-\u024F\-]{2,}){0,5})(?=[,.;]|\s+is\b|\s+holds\b)",
        re.I,
    ),
)

_ALIAS_ROLES = {
    "theorem",
    "lemma",
    "proposition",
    "corollary",
    "claim",
    "concept",
    "conjecture",
    "hypothesis",
    "assumption",
}
_DEF_ROLES = {"definition", "concept", "assumption", "paragraph", "theorem", "lemma"}


def search_normalize(text: str) -> str:
    """Fold Unicode, ligatures, dashes, and diacritics strictly for index keys."""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKC", text.translate(_LIGATURES))
    folded = _DASHES.sub("-", folded)
    folded = unicodedata.normalize("NFKD", folded)
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = unicodedata.normalize("NFKC", folded)
    return re.sub(r"\s+", " ", folded).casefold().strip()


def search_tokens(text: str) -> list[str]:
    """Tokenize normalized text, keeping both hyphenated compounds and parts."""
    norm = search_normalize(text)
    tokens: list[str] = []
    for tok in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", norm):
        tokens.append(tok)
        if "-" in tok:
            tokens.extend(part for part in tok.split("-") if part)
    return tokens


def char_ngrams(text: str, n: int = 3) -> set[str]:
    norm = re.sub(r"\s+", " ", search_normalize(text))
    if not norm:
        return set()
    if len(norm) <= n:
        return {norm}
    return {norm[i : i + n] for i in range(len(norm) - n + 1)}


def ngram_jaccard(a: str, b: str, n: int = 3) -> float:
    ga, gb = char_ngrams(a, n), char_ngrams(b, n)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def _unit_anchors(unit_dict: dict, limit: int = 2) -> list[dict]:
    unit = Unit(**{k: v for k, v in unit_dict.items() if k not in ("text", "page")})
    return [a.model_dump() for a in unit.anchors()[:limit]]


def _clean_phrase(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip(" .,:;\"'()")


def build_alias_index(units: list[dict]) -> list[dict]:
    """Index named results (parenthetical headers and appositives) per unit."""
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    generic_header = re.compile(
        r"^(?:Theorem|Lemma|Proposition|Corollary|Claim|Informal|Formal)\b"
        r"|\b(?:of\s+Ref|formalized\s+in|proved\s+in|see\s+also|adapted\s+from)\b",
        re.I,
    )
    for unit in units:
        if unit.get("role") not in _ALIAS_ROLES:
            continue
        text = unit.get("text") or ""
        if not text:
            continue
        candidates: list[tuple[str, bool]] = []
        m = _PARENTHETICAL_TITLE.match(text.strip())
        if m:
            raw_header = re.sub(r"\[[^\]]*\]", "", m.group(1))
            raw_header = raw_header.split(";")[0].strip()
            if raw_header and not generic_header.search(raw_header):
                candidates.append((raw_header, True))
        for pattern in (_APPOSITIVE_ALIAS, _THE_NAMED_RESULT):
            for hit in pattern.finditer(text[:900]):
                candidates.append((hit.group(1), False))
        anchors = _unit_anchors(unit)
        if not anchors:
            continue
        for raw, from_header in candidates:
            title = _clean_phrase(raw)
            key = search_normalize(title)
            if not key or len(key) < 4 or key in _STOP_WORDS or len(key.split()) > 6:
                continue
            if (key, unit["id"]) in seen:
                continue
            seen.add((key, unit["id"]))
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "unit_id": unit["id"],
                    "role": unit["role"],
                    "label": unit.get("label") or "",
                    "page": unit.get("page") or 0,
                    "from_header": from_header,
                    "anchors": anchors,
                }
            )
    return entries


def build_definition_glossary(units: list[dict]) -> list[dict]:
    """Index conservative term/assumption definitions preferring earliest occurrences."""
    entries: list[dict] = []
    seen_keys: set[str] = set()
    for unit in units:
        if unit.get("role") not in _DEF_ROLES:
            continue
        text = unit.get("text") or ""
        if not text:
            continue
        anchors = _unit_anchors(unit)
        if not anchors:
            continue
        for pattern in _DEFINITIONAL_PATTERNS:
            for hit in pattern.finditer(text[:1400]):
                term = _clean_phrase(hit.group(1))
                key = search_normalize(term)
                words = [w for w in search_tokens(term) if w not in _STOP_WORDS]
                if not key or not words or len(key) < 2 or len(term.split()) > 6:
                    continue
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                entries.append(
                    {
                        "key": key,
                        "term": term,
                        "unit_id": unit["id"],
                        "role": unit["role"],
                        "label": unit.get("label") or "",
                        "page": unit.get("page") or 0,
                        "anchors": anchors,
                    }
                )
    return entries


def lookup_deterministic_matches(
    facet_text: str,
    facet_kind: str,
    alias_index: list[dict],
    glossary: list[dict],
    excluded_units: set[str] | None = None,
    *,
    acronym_index: list[dict] | None = None,
    quantity_index: list[dict] | None = None,
) -> list[dict]:
    """Channel C lookup over alias_index, definition_glossary, acronyms, and quantities."""
    norm_query = search_normalize(facet_text)
    if not norm_query:
        return []
    excluded = excluded_units or set()
    query_tokens = {t for t in search_tokens(norm_query) if t not in _STOP_WORDS}

    pools: list[tuple[str, list[dict]]] = [("alias", alias_index)]
    if facet_kind in ("definition", "condition", "claim", "method_apparatus", "control_assumption"):
        pools.append(("glossary", glossary))
    if acronym_index and facet_kind in ("definition", "method_apparatus", "claim", "alias"):
        pools.append(("acronym", acronym_index))
    if quantity_index and facet_kind in ("quantity_metric", "figure_evidence", "claim", "control_assumption"):
        pools.append(("quantity", quantity_index))

    best_by_unit: dict[str, dict] = {}
    for channel_name, rows in pools:
        for row in rows:
            unit_id = row["unit_id"]
            if unit_id in excluded:
                continue
            key = row["key"]
            score = 0.0
            if channel_name == "acronym":
                if key in query_tokens or (row.get("expansion_key") and row["expansion_key"] in norm_query):
                    score = 0.95
            elif channel_name == "quantity":
                raw_norm = search_normalize(row.get("raw") or "")
                if raw_norm and len(raw_norm) >= 3 and raw_norm in norm_query:
                    score = 0.98
            elif key in norm_query or (len(norm_query) >= 4 and norm_query in key):
                score = 1.0
            else:
                key_tokens = {t for t in search_tokens(key) if t not in _STOP_WORDS}
                overlap = (len(key_tokens & query_tokens) / len(key_tokens)) if key_tokens else 0.0
                jac = ngram_jaccard(key, norm_query)
                if overlap >= 0.8:
                    score = 0.85 * overlap
                elif jac >= 0.45:
                    score = jac
            if score < 0.45:
                continue
            prev = best_by_unit.get(unit_id)
            if prev is None or score > prev["score"]:
                best_by_unit[unit_id] = {
                    "unit_id": unit_id,
                    "role": row["role"],
                    "label": row.get("label") or "",
                    "page": row.get("page") or 0,
                    "score": round(score, 4),
                    "channel": channel_name,
                    "matched_key": key,
                    "anchors": row.get("anchors") or [],
                }
    return sorted(
        best_by_unit.values(),
        key=lambda item: (-item["score"], item["page"], item["unit_id"]),
    )
