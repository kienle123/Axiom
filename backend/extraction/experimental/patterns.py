"""Compiled regex patterns and domain-general configuration tables for experimental extraction."""

import re

from ...core.config import get_config as get_core_config
from ..config import get_config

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
