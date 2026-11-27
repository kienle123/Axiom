"""Pinned local CPU parsing; never downloads models during analysis."""

import importlib.metadata
import re
import threading
from functools import lru_cache

from .chunking import LABEL
from .offline_indices import search_normalize, search_tokens

MODEL = "en_core_web_sm"
NLP_VERSION = "spacy-rules-v5"
_LOCK = threading.RLock()
_EQUATION_ABBREVIATION = re.compile(r"\b(?:eqs?|eqns?)\.$", re.I)
_REFERENCE_NUMBER = re.compile(rf"^\(?{LABEL}\)?(?=[\s,.;:)]|$)", re.I)
_CONDITION_LEAD = re.compile(
    r"^\s*(?:Assuming|Assume|Suppose|Under|Provided(?:\s+that)?|If|For\s+(?:any|all|every))\b",
    re.I,
)
_LEADING_HEADER = re.compile(
    rf"^(?:Theorem|Lemma|Proposition|Corollary|Claim|Definition|Assumption|Conjecture|Proof)\s*(?:{LABEL})?(?:\s*\([^)]*\))?[.:—]?\s*",
    re.I,
)
_ALIAS_PHRASE = re.compile(
    r"\b([A-Z][A-Za-z0-9\u00C0-\u024F'–—-]{2,}(?:[–—\-\s]+[A-Z][A-Za-z0-9\u00C0-\u024F'–—-]{2,})*)"
    r"(?:\s+(?:theorem|lemma|conjecture|inequality|bound|criterion|principle|transition))?\b"
)
_NEGATED_RE = re.compile(r"\b(?:not|never|without|independent of|rather than|instead of)\b", re.I)
_FUTURE_RE = re.compile(
    r"\b(?:plan to|propose to|intend to|future experiment|future work|in future|later work|left (?:for|to) future|remains? (?:for|to) future)\b"
    r"|\bwill\s+(?:be\s+)?(?:investigated|explored|studied|tested|measured|addressed|pursued)\s+(?:in\s+)?(?:future|later|subsequent|forthcoming)\b",
    re.I,
)
_CONTRAST_RE = re.compile(
    r"\b(?:unlike|similar to|similarly(?: to)?|see also|analogous to|along the same lines|along same lines|identical to)\b",
    re.I,
)

ROLE_PRIORS: dict[str, dict[str, float]] = {
    "condition": {
        "assumption": 1.30,
        "hypothesis": 1.25,
        "theorem": 1.15,
        "lemma": 1.15,
        "proposition": 1.10,
        "definition": 1.10,
        "concept": 1.10,
        "paragraph": 0.90,
    },
    "alias": {
        "theorem": 1.35,
        "lemma": 1.30,
        "proposition": 1.25,
        "corollary": 1.25,
        "hypothesis": 1.25,
        "claim": 1.15,
        "concept": 1.15,
        "paragraph": 0.75,
    },
    "definition": {
        "definition": 1.35,
        "concept": 1.35,
        "assumption": 1.20,
        "equation": 1.20,
        "mathematical_relation": 1.20,
        "paragraph": 0.95,
    },
    "claim": {
        "theorem": 1.15,
        "lemma": 1.15,
        "proposition": 1.10,
        "corollary": 1.05,
        "claim": 1.05,
        "proof": 1.00,
        "derivation": 1.05,
        "paragraph": 0.90,
    },
}


@lru_cache(maxsize=1)
def engine():
    import spacy
    from spacy.matcher import DependencyMatcher, Matcher

    spacy.require_cpu()
    try:
        nlp = spacy.load(MODEL, exclude=["ner"])
    except OSError as exc:
        raise ValueError(
            "The local spaCy model is missing. Reinstall Axiom to enable CPU analysis; no model is downloaded automatically."
        ) from exc
    syntactic = DependencyMatcher(nlp.vocab)
    syntactic.add(
        "REASONING_INPUT",
        [
            [
                {
                    "RIGHT_ID": "verb",
                    "RIGHT_ATTRS": {
                        "POS": "VERB",
                        "LEMMA": {
                            "IN": [
                                "use",
                                "apply",
                                "combine",
                                "invoke",
                                "derive",
                                "obtain",
                                "deduce",
                                "assume",
                                "follow",
                                "require",
                            ]
                        },
                    },
                },
                {
                    "LEFT_ID": "verb",
                    "REL_OP": ">>",
                    "RIGHT_ID": "input",
                    "RIGHT_ATTRS": {"POS": {"IN": ["NOUN", "PROPN", "PRON"]}},
                },
            ]
        ],
    )
    matcher = Matcher(nlp.vocab)
    matcher.add(
        "EXPLICIT_REASONING",
        [
            [{"LOWER": {"IN": ["using", "by", "from", "assuming", "applying", "combining", "requires"]}}],
            [
                {
                    "LEMMA": {"IN": ["use", "apply", "combine", "invoke", "derive", "obtain", "require"]},
                    "POS": "VERB",
                }
            ],
        ],
    )
    return nlp, syntactic, matcher


def identity():
    return {
        "engine": NLP_VERSION,
        "spacy": importlib.metadata.version("spacy"),
        "model": MODEL,
        "model_version": importlib.metadata.version(MODEL),
    }


def has_guardrail_flags(text: str) -> dict[str, bool]:
    return {
        "negated": bool(_NEGATED_RE.search(text)),
        "future": bool(_FUTURE_RE.search(text)),
        "contrast": bool(_CONTRAST_RE.search(text)),
    }


def _facets_from_doc(doc, cleaned: str, idf_map: dict[str, float]) -> list[dict]:
    facets: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    def add_facet(kind: str, facet_text: str, base_weight: float) -> None:
        trimmed = re.sub(r"\s+", " ", facet_text).strip(" .,:;")
        norm = search_normalize(trimmed)
        if not norm or len(norm) < 3 or (kind, norm) in seen_keys:
            return
        seen_keys.add((kind, norm))
        toks = [t for t in search_tokens(trimmed) if len(t) >= 2]
        mean_idf = (sum(idf_map.get(t, 1.0) for t in toks) / len(toks)) if toks else 1.0
        weight = round(base_weight * max(0.75, min(2.0, mean_idf)), 4)
        facets.append({"kind": kind, "text": trimmed, "weight": weight, "tokens": toks})

    for sent in doc.sents:
        stext = sent.text.strip()
        if _CONDITION_LEAD.match(stext):
            add_facet("condition", stext, 1.35)
            # Also inspect subordinate noun phrases inside condition clauses.
            for chunk in sent.noun_chunks:
                if len(chunk.text.strip()) >= 4 and not chunk.root.is_stop:
                    add_facet("definition", chunk.text, 1.05)

    for hit in _ALIAS_PHRASE.finditer(_LEADING_HEADER.sub("", cleaned[:1500])):
        phrase = hit.group(0).strip()
        words = phrase.split()
        if (len(words) >= 2 or "-" in phrase or "\u2013" in phrase) and len(phrase) >= 5:
            add_facet("alias", phrase, 1.45)

    noun_scores: list[tuple[float, str]] = []
    for chunk in doc.noun_chunks:
        ctext = _LEADING_HEADER.sub("", chunk.text).strip()
        if len(ctext) < 4 or chunk.root.is_stop:
            continue
        toks = [t for t in search_tokens(ctext) if len(t) >= 2]
        if not toks:
            continue
        score = sum(idf_map.get(t, 1.0) for t in toks) / len(toks)
        noun_scores.append((score, ctext))
    noun_scores.sort(key=lambda item: (-item[0], item[1]))
    for _, phrase in noun_scores[:4]:
        add_facet("definition", phrase, 1.0)

    core = _LEADING_HEADER.sub("", cleaned).strip()
    add_facet("claim", core if len(core) >= 8 else cleaned, 1.1)
    return facets


def decompose_facets_batch(texts: list[str], idf: dict[str, float] | None = None) -> list[list[dict]]:
    """Batch Stage 1 syntactic facet decomposition via a single spaCy nlp.pipe pass."""
    results: list[list[dict]] = [[] for _ in texts]
    non_empty = [(idx, t.strip()) for idx, t in enumerate(texts) if t and t.strip()]
    if not non_empty:
        return results
    nlp, _, _ = engine()
    idf_map = idf or {}
    with _LOCK:
        docs = nlp.pipe([cleaned[:3000] for _, cleaned in non_empty], batch_size=24, n_process=1)
        for (idx, cleaned), doc in zip(non_empty, docs, strict=True):
            results[idx] = _facets_from_doc(doc, cleaned, idf_map)
    return results


def decompose_facets(text: str, idf: dict[str, float] | None = None) -> list[dict]:
    """Stage 1 syntactic clause and facet decomposition for scattered-support queries."""
    return decompose_facets_batch([text], idf=idf)[0]


def sentences(texts):
    nlp, dependency, matcher = engine()
    result = []
    with _LOCK:
        for doc in nlp.pipe(texts, batch_size=24, n_process=1):
            rows = []
            matches = dependency(doc)
            spans = []
            for sentence in doc.sents:
                # Keep the equation number with its cue when the PDF abbreviation
                # is mistaken for the end of a sentence.
                if (
                    spans
                    and _EQUATION_ABBREVIATION.search(spans[-1].text.rstrip())
                    and _REFERENCE_NUMBER.match(sentence.text.lstrip())
                ):
                    spans[-1] = doc[spans[-1].start : sentence.end]
                else:
                    spans.append(sentence)
            for sentence in spans:
                text = sentence.text
                flags = has_guardrail_flags(text)
                rows.append(
                    {
                        "start": sentence.start_char,
                        "end": sentence.end_char,
                        "text": text,
                        **flags,
                        "dependency_matches": len(dependency(sentence.as_doc())),
                        "input_spans": [
                            {
                                "start": doc[token_ids[1]].left_edge.idx - sentence.start_char,
                                "end": doc[token_ids[1]].right_edge.idx
                                + len(doc[token_ids[1]].right_edge)
                                - sentence.start_char,
                                "verb": doc[token_ids[0]].lemma_,
                            }
                            for _, token_ids in matches
                            if sentence.start <= token_ids[0] < sentence.end
                            and sentence.start <= token_ids[1] < sentence.end
                        ],
                        "cue_matches": len(matcher(sentence.as_doc())),
                        "verbs": [t.lemma_ for t in sentence if t.pos_ == "VERB"],
                    }
                )
            result.append({"sentences": rows, "tokens": len(doc)})
    return result
