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

from .classification import classify_experimental_sentence, extract_clause_relations, is_experimental_paper
from .extraction import extract_experimental_structure
from .patterns import _SHARED_TERM_STOP, _SI_UNITS, EXPERIMENTAL_VERSION
from .quantities import (
    build_quantity_index,
    extract_acronyms,
    extract_quantities,
    fold_with_map,
    format_quantity_fields,
    map_span,
    quantities_equivalent,
)
from .references import (
    extract_figure_refs,
    extract_methods_pointers,
    resolve_methods_pointer,
    subfigure_span,
)

__all__ = [
    "EXPERIMENTAL_VERSION",
    "_SHARED_TERM_STOP",
    "_SI_UNITS",
    "build_quantity_index",
    "classify_experimental_sentence",
    "extract_acronyms",
    "extract_clause_relations",
    "extract_experimental_structure",
    "extract_figure_refs",
    "extract_methods_pointers",
    "extract_quantities",
    "fold_with_map",
    "format_quantity_fields",
    "is_experimental_paper",
    "map_span",
    "quantities_equivalent",
    "resolve_methods_pointer",
    "subfigure_span",
]
