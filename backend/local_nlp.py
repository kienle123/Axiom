"""Pinned local CPU parsing; never downloads models during analysis."""

import importlib.metadata
import re
import threading
from functools import lru_cache

from .chunking import LABEL

MODEL = "en_core_web_sm"
NLP_VERSION = "spacy-rules-v3"
_LOCK = threading.RLock()
_EQUATION_ABBREVIATION = re.compile(r"\b(?:eqs?|eqns?)\.$", re.I)
_REFERENCE_NUMBER = re.compile(rf"^\(?{LABEL}\)?(?=[\s,.;:)]|$)", re.I)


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
                rows.append(
                    {
                        "start": sentence.start_char,
                        "end": sentence.end_char,
                        "text": text,
                        "negated": bool(
                            re.search(
                                r"\b(?:not|never|without|independent of|rather than|instead of)\b", text, re.I
                            )
                        ),
                        "future": bool(
                            re.search(
                                r"\b(?:will|plan to|propose to|intend to|future experiment)\b", text, re.I
                            )
                        ),
                        "contrast": bool(
                            re.search(
                                r"\b(?:unlike|similar to|similarly(?: to)?|see also|analogous to|along the same lines|along same lines|identical to)\b",
                                text,
                                re.I,
                            )
                        ),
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
