"""Domain-general, non-LLM offline NLP extraction for experimental scientific papers.

Recovers experimental provenance without explicit Theorem/Proof headings using:
1. Ligature-safe offset folding so regex/NLP matches preserve verbatim PDF quotes.
2. Schwartz-Hearst acronym-expansion indexing (including hyphenated compounds).
3. SI-normalized quantitative measurement, uncertainty (standard, shorthand 2.42(20),
   asymmetric, scientific notation), unit, and statistical-metric extraction.
4. Figure/subfigure/table and Methods/Supplementary pointer resolution.
5. Domain-agnostic epistemic sentence zoning (active and passive experimental voice).
6. Multi-section claim consolidation, section-balanced selection, claim hierarchy,
   spaCy dependency-bound model comparison, proximity-scoped experiment/method linking,
   and strict-adjacency demonstrative coreference.
"""

import math
import re
from collections import defaultdict

from ..core.config import get_config as get_core_config
from .config import get_config
from .indices import search_normalize, search_tokens
from .local_nlp import engine as spacy_engine

EXPERIMENTAL_VERSION = "exp-nlp-v2"
_CFG = get_config()
_SHARED_TERM_STOP = frozenset(get_core_config().stopwords.base) | frozenset(_CFG.stopwords.experimental_extra)

_LIGATURE_MAP = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "ft",
    "\ufb06": "st",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
}

# Figure, subfigure, table, and Methods/Supplementary references.
_FIG_REF = re.compile(
    r"\b(?P<prefix>(?:Extended\s+Data|Supplementary)\s+)?"
    r"(?P<kind>Figs?\.?|Figures?|Tables?)\s*"
    r"(?P<num>(?:S|ED)?\d+)"
    r"(?P<panels>[a-z](?:\s*(?:,|and|&|-)\s*[a-z])*)?"
    r"(?=\s|[.,;:)\]]|$)",
    re.I,
)
_METHODS_REF = re.compile(
    r"\((?:see\s+)?(?:['\"\u2018\u2019\u201c\u201d](?P<subsec>[^'\"\u2018\u2019\u201c\u201d]{3,65})"
    r"['\"\u2018\u2019\u201c\u201d]\s+in\s+)?"
    r"(?P<target>Methods|Materials\s+and\s+Methods|Extended\s+Data|"
    r"Supplementary\s+(?:Information|Material|Note|Text|Methods))"
    r"(?:,\s*(?:section|Sec\.?|Note)\s*(?P<sec>[A-Za-z0-9.]+))?[^)]{0,40}\)",
    re.I,
)
_SUBFIGURE_PANEL = re.compile(r"(?:^|\s)\(([a-h])\)\s+", re.M)

# Schwartz-Hearst candidate acronym inside parentheses.
_ACRONYM_CAND = re.compile(r"\(([A-Za-z][A-Za-z0-9.\-]{1,9})\)")
_ACRONYM_STOP = frozenset(_CFG.stopwords.acronym_stop)

# SI unit normalization table: unit_key -> (dimension, multiplier_to_SI_base).
_SI_UNITS: dict[str, tuple[str, float]] = dict(_CFG.experimental.si_units)

_UNIT = (
    r"(?:%|km|cm|mm|µm|μm|um|nm|pm|m|ms|µs|μs|us|ns|ps|fs|s|min|hr|h|"
    r"THz|GHz|MHz|kHz|Hz|mK|µK|μK|K|°C|GeV|MeV|keV|meV|µeV|μeV|eV|kW|mW|µW|μW|nW|W|"
    r"mV|µV|μV|V|mA|µA|μA|nA|A|dB|mbar|bar|GPa|MPa|kPa|Pa|T|mT|µT|μT|mM|µM|μM|nM|M|mol|mg|µg|μg|kg|g)"
)

# Scientific notation with error bars: (3.2 ± 0.4) x 10^-5 M  or  3.2 ± 0.4 × 10^{-5}
_SCI_UNCERTAINTY_QTY = re.compile(
    r"(?:(?P<sym>[A-Za-z][A-Za-z0-9_]{0,8})\s*=\s*)?"
    r"\(?(?P<val>-?\d+(?:\.\d+)?)\s*(?:±|\+/-|\+-)\s*(?P<err>\d+(?:\.\d+)?)\)?"
    r"\s*(?:[×x*]\s*10\^?\{?(?P<exp>[-+]?\d+)\}?|[eE](?P<eexp>[-+]?\d+))"
    rf"(?:\s*(?P<unit>{_UNIT}))?(?![A-Za-z0-9])"
)
# Asymmetric uncertainty: 125^{+12}_{-8} µs  or  125 +12/-8 µs  or  125 (+12, -8) µs
_ASYM_UNCERTAINTY_QTY = re.compile(
    r"(?:(?P<sym>[A-Za-z][A-Za-z0-9_]{0,8})\s*=\s*)?"
    r"(?P<val>-?\d+(?:\.\d+)?)\s*"
    r"(?:"
    r"\^\{\+(?P<up1>\d+(?:\.\d+)?)\}_\{-(?P<dn1>\d+(?:\.\d+)?)\}"
    r"|\+(?P<up2>\d+(?:\.\d+)?)\s*/\s*-(?P<dn2>\d+(?:\.\d+)?)"
    r"|\(\+(?P<up3>\d+(?:\.\d+)?)\s*,\s*-(?P<dn3>\d+(?:\.\d+)?)\)"
    r")"
    rf"(?:\s*(?P<unit>{_UNIT}))?(?![A-Za-z0-9])"
)
# Standard symmetric uncertainty: S = 2.42 ± 0.20  or  (97.1 ± 0.2)%
_UNCERTAINTY_QTY = re.compile(
    r"(?:(?P<sym>[A-Za-z][A-Za-z0-9_]{0,8})\s*=\s*)?"
    r"\(?(?P<val>-?\d+(?:\.\d+)?)\s*(?:±|\+/-|\+-)\s*(?P<err>\d+(?:\.\d+)?)\)?"
    rf"(?:\s*(?P<unit>{_UNIT}))?(?![A-Za-z0-9])"
)
# Physics shorthand uncertainty: 2.42(20), 85.4(12) µs, 1.234(5) eV
_SHORTHAND_UNCERTAINTY_QTY = re.compile(
    r"(?:(?P<sym>[A-Za-z][A-Za-z0-9_]{0,8})\s*=\s*)?"
    r"(?P<val>-?\d+\.\d+)\((?P<err>\d{1,3})\)"
    rf"(?:\s*(?P<unit>{_UNIT}))?(?![A-Za-z0-9])"
)
# Pure scientific notation: 3.2 × 10^-5 M  or  1.2e3 samples
_SCI_PLAIN_QTY = re.compile(
    r"(?:(?P<sym>[A-Za-z][A-Za-z0-9_]{0,8})\s*=\s*)?"
    r"(?P<val>-?\d+(?:\.\d+)?)\s*"
    r"(?:[×x]\s*10\^?\{?(?P<exp>[-+]?\d+)\}?|[eE](?P<eexp>[-+]?\d+))"
    rf"(?:\s*(?P<unit>{_UNIT}))?(?![A-Za-z0-9])"
)
_PVALUE_QTY = re.compile(
    r"\bp(?:-value)?\s*(?:of\s+|(?P<op>≤|<=|<|=|≈)\s*)"
    r"(?P<val>0?\.\d+(?:[eE][-+]?\d+)?|\d+(?:\.\d+)?\s*[×x]\s*10\^?\{?[-+]?\d+\}?)",
    re.I,
)
_TRIALS_QTY = re.compile(
    r"\b(?:(?P<sym>[nNkKmM])\s*=\s*)?(?P<val>\d{2,7})\s+"
    r"(?P<kind>trials?|events?|runs?|samples?|measurements?|repetitions?|counts?|replicates?|"
    r"photons?|qubits?|atoms?|cells?|mice|patients?|subjects?|epochs?|benchmarks?|datasets?)\b",
    re.I,
)
_SIGMA_QTY = re.compile(r"\b(?P<val>\d+(?:\.\d+)?)\s*(?:σ|sigma|s\.d\.|standard\s+deviations?)\b", re.I)
_PARAM_UNIT_QTY = re.compile(rf"(?<![A-Za-z0-9.])(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{_UNIT})(?![A-Za-z0-9])")
_BOUND_QTY = re.compile(
    r"\b(?P<sym>[A-Z][A-Za-z0-9_]{0,5})\s*(?P<op>≤|<=|≥|>=|<|>|=)\s*"
    r"(?P<val>-?\d+(?:\.\d+)?(?:\s*√\s*\d+)?)(?![A-Za-z0-9])"
)

# Generic non-scientific metadata / boilerplate filters (no paper-specific literals).
_AFFILIATION_OR_META = re.compile(
    r"(?:Present\s+address:|Department\s+of\s+|University\s+of\s+|Institute\s+of\s+|"
    r"P\.O\.\s*Box|©|\(c\)\s*\d{4}|copyright\s+\d{4}|all\s+rights\s+reserved|"
    r"arXiv:\d|mailto:|@\w+\.\w+|^\s*ACKNOWLEDGEMENTS?\b|^\s*We\s+thank\s+|"
    r"Author\s+Contributions|Competing\s+(?:financial\s+)?interests)",
    re.I,
)
_AUTHOR_LINE = re.compile(r"(?:[A-Z]\.\s*){1,3}[A-Z][a-z\u00C0-\u024F]+\s*,\s*\d")

# Domain-agnostic epistemic / rhetorical zone cues (matched on ligature-folded text).
_HYPOTHESIS_BOUND_CUE = re.compile(
    r"\b(?:predicts?\s+(?:that|[a-z]+\s+[a-z]+)|inequality\s+holds\s+under|theoretical\s+(?:bound|limit|prediction|model)|"
    r"classical\s+(?:bound|limit)|null[\-\s]hypothesis|competing\s+(?:model|hypothesis|theory)|"
    r"incompatible\s+with\s+the\s+predictions|fundamental(?:ly)?\s+incompatible|"
    r"baseline\s+(?:model|theory|prediction)|scaling[\-\s]law[\-\sA-Z0-9]*\s+predicts|"
    r"we\s+(?:consider|test|evaluate|investigate)\s+(?:whether|a\s+[\w\-]+\s+(?:test|model|hypothesis)))\b",
    re.I,
)
_APPARATUS_METHOD_CUE = re.compile(
    r"\b(?:we\s+(?:implement|employ|use|generate|prepare|build|fabricate|construct|realize|realise|"
    r"train|synthesize|culture|assemble|configure|sequence)|"
    r"(?:is|are|was|were)\s+(?:initiali[sz]ed|generated|prepared|fabricated|cooled|mounted|grown|"
    r"cultured|synthesized|trained|evaluated|separated|detected|recorded|coupled|driven|rotated|"
    r"sequenced|imaged)\s+(?:by|in|at|using|with)|"
    r"consists?\s+of|time\s+window\s+during|separation\s+of\s+the\s+.*defines|"
    r"experimental\s+(?:setup|apparatus|protocol|procedure|pipeline|platform)|"
    r"random\s+number\s+generator|beam-?splitter|cryostat|cavity|interferometer|spectrometer|"
    r"microscope|detector|resonator|transmon|qubit|assay|sequencer|chromatograph|diffractometer)\b",
    re.I,
)
_CONTROL_CHECK_CUE = re.compile(
    r"\b(?:characteri[sz](?:e|es|ed|ing|ation)|calibrat(?:e|es|ed|ing|ion)|"
    r"control\s+(?:experiment|run|group|sample|measurement|condition|cohort)|"
    r"ablation(?:\s+study)?|negative\s+control|positive\s+control|placebo|sham|blinded|randomized|"
    r"accounted\s+for|corrected\s+for|dark\s+counts?|background\s+(?:level|subtraction|noise|counts?)|"
    r"noise\s+floor|systematic\s+(?:error|uncertainty|bias|check)|cross-validation|"
    r"visibility\s+of|fidelity\s+of|remaining\s+errors?|benchmarking|"
    r"to\s+(?:rule\s+out|exclude|suppress|verify|eliminate|ensure|mitigate|close))\b",
    re.I,
)
_STATISTICAL_CUE = re.compile(
    r"\b(?:p-value|p\s*(?:≤|<=|<|=)\s*0?\.\d|null[\-\s]hypothesis|statistical\s+(?:analysis|test|significance)|"
    r"confidence\s+interval|credible\s+interval|chi-squared|anova|t-test|mann-whitney|bonferroni|"
    r"false\s+discovery\s+rate|effect\s+size|makes?\s+no\s+assumption|"
    r"allows?\s+for\s+[\w\-\s]{2,30}(?:memory|correlation|dependence|heterogeneity|variance)|"
    r"assuming\s+independent\s+and\s+identically|i\.i\.d\.|gaussian\s+(?:statistics|noise|assumption)|"
    r"systematic\s+(?:error|uncertainty)|error\s+bars?|standard\s+(?:error|deviation)|"
    r"estimated\s+total\s+error|regression\s+analysis|bayesian\s+inference)\b",
    re.I,
)
_OBSERVATION_CUE = re.compile(
    r"\b(?:we\s+(?:find|obtain|observe|measure|record|report|achieve|detect|demonstrate|attain|reach|"
    r"perform|conduct|carry\s+out)|"
    r"(?:is|are|was|were)\s+(?:observed|measured|found|obtained|recorded|detected|achieved|rejected|attained)|"
    r"(?:yields?|achieves?|gives?|displays?|shows?|presents?|attains?|reaches?)\s+"
    r"(?:a\s+|an\s+|remaining\s+|strong\s+|near-unity\s+|high\s+|low\s+)?"
    r"(?:accuracy|precision|recall|f1|auc|fidelity|visibility|coherence|correlation|value|error|"
    r"p-value|violation|contrast|rate|efficiency|yield|expression|reduction|improvement|gain|s\s*=)|"
    r"resulting\s+in\s+(?:a\s+|an\s+)?(?:rejection|increase|decrease|reduction|improvement))\b",
    re.I,
)
_INTERPRETATION_CUE = re.compile(
    r"\b(?:rules?\s+out|violat(?:e|es|ed|ing|ion)|outperforms?|surpasses?|exceeds?|"
    r"places?\s+(?:the\s+)?strongest\s+restrictions|excludes?\s+(?:all\s+)?models|directly\s+tests?|"
    r"consistent\s+with|agrees?\s+with|in\s+agreement\s+with|as\s+expected\s+for|confirms?|"
    r"deviates?\s+from|cannot\s+exclude|limited\s+by|realizes?\s+the\s+first|"
    r"enables?\s+us\s+to|strong\s+evidence\s+(?:for|against)|demonstrates?\s+that)\b",
    re.I,
)
_ASSUMPTION_CUE = re.compile(
    r"\b(?:without\s+(?:introducing\s+)?(?:extra|additional)\s+assumptions?|"
    r"assumptions?\s+(?:made\s+in|underlying|required)|"
    r"assuming\s+(?:independent|no\s+|perfect|that|gaussian|stationarity)|"
    r"theories\s+that\s+accept\s+that|makes?\s+no\s+assumption|under\s+the\s+assumption)\b",
    re.I,
)
_CONTRADICTS_CUE = re.compile(
    r"\b(?:rules?\s+out|violat(?:e|es|ed|ing|ion)|reject(?:s|ed|ing|ion)?\s+(?:of\s+)?(?:the\s+)?null|"
    r"excludes?\s+(?:all\s+)?models|incompatible\s+with|contradicts?|exceeds?\s+the\s+(?:classical|theoretical)|"
    r"outperforms?|surpasses?|refutes?|falsifies?)\b",
    re.I,
)
_SUPPORTS_THEORY_CUE = re.compile(
    r"\b(?:consistent\s+with|agrees?\s+with|in\s+agreement\s+with|as\s+expected\s+for|confirms?|"
    r"matches?\s+the\s+(?:prediction|model|theory)|supports?\s+the\s+(?:prediction|model|hypothesis))\b",
    re.I,
)
_DEMO_COREF = re.compile(
    r"^(?:In\s+this\s+(?:case|regime|setting|experiment|analysis)|"
    r"For\s+this\s+(?P<np1>[\w\-\s]{2,28})|"
    r"These\s+(?P<np2>[\w\-]{2,20})|"
    r"This\s+(?P<np3>result|observation|measurement|setup|analysis|method|protocol|assay|model|finding|test)|"
    r"Our\s+(?:observation|experiment|analysis)|Being\s+free\s+of|From\s+these\s+(?P<np4>[\w\-]{2,20})|"
    r"Together\s+with\s+this)\b",
    re.I,
)
_SCHEMATIC_CAPTION = re.compile(
    r"\b(?:schematic|diagram|experimental\s+reali[sz]ation|setup|layout|apparatus|architecture|workflow|pipeline)\b",
    re.I,
)
_DATA_CAPTION = re.compile(
    r"\b(?:results?|measurements?|correlations?|fidelity|visibility|coherence|accuracy|p-value|trials?|"
    r"data|error\s+bars?|spectrum|plot|histogram|benchmark|ablation|expression|survival|curve)\b",
    re.I,
)
_HYPOTHETICAL_OR_FUTURE = re.compile(
    r"\b(?:provides?\s+intriguing\s+prospects|opens?\s+the\s+possibility|in\s+combination\s+with|"
    r"future\s+(?:experiment|work|study)|plan\s+to|propose\s+to|intend\s+to|may\s+enable|"
    r"could\s+be\s+used|we\s+propose\s+to)\b",
    re.I,
)
_PREVIOUS_WORK_ONLY = re.compile(
    r"\b(?:previous\s+(?:experiments?|studies|work|methods?)|in\s+his\s+seminal\s+work|"
    r"for\s+more\s+than\s+\d+\s+years|has\s+been\s+(?:addressed|closed|studied)\s+(?:with|in)|"
    r"was\s+proposed\s+by|poses\s+two\s+main\s+challenges)\b",
    re.I,
)
_OBSERVED_RESULT_VOICE = re.compile(
    r"\b(?:we\s+(?:find|obtain|observe|measure|record|report|achieve|attain)|"
    r"our\s+(?:observation|experiment|measurement|measured|data|method|model|architecture|system|device|results?)|"
    r"this\s+result|null[\-\s]hypothesis.*rejected|resulting\s+in\s+a\s+rejection)\b",
    re.I,
)
_EXPECTED_OR_THEORETICAL = re.compile(
    r"\b(?:is\s+(?:thus\s+)?expected\s+to|theory\s+predicts|theoretically\s+predicted|"
    r"predicted\s+to\s+(?:violate|exceed|increase|decrease))\b",
    re.I,
)
_THEORY_STATEMENT = re.compile(
    r"\b(?:is\s+(?:thus\s+)?expected\s+to|theory\s+predicts|showed\s+that\s+in\s+any|"
    r"theoretically\s+predicted|scaling\s+law\s+predicts)\b",
    re.I,
)
_EXPERIMENTAL_SECTION = re.compile(
    r"\b(?:methods?|materials\s+and\s+methods|experimental(?:\s+(?:setup|results?|methods?|verification|validation))?|"
    r"empirical(?:\s+(?:evaluation|results?))?|experiments?|ablation|extended\s+data)\b",
    re.I,
)

# Verbs for spaCy dependency-bound comparison resolution.
_CONTRAST_VERBS = frozenset(_CFG.experimental.verbs.contrast)
_SUPPORT_VERBS = frozenset(_CFG.experimental.verbs.support)
_CONTRAST_CONJ = frozenset(_CFG.experimental.verbs.contrast_conjunctions)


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

    # Map Methods/Supplementary units to existing or lazily-created method nodes for pointer resolution.
    method_node_by_unit: dict[str, object] = {}
    for rec in active_records:
        if rec["node"].type.value == "method":
            method_node_by_unit.setdefault(rec["unit"].id, rec["node"])

    # 5. Synthesize hardened, role-validated, provenance-anchored experimental edges.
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
