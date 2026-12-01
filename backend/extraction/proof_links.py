"""Text evidence for proofs and derivations placed away from their statements."""

import re
from collections import defaultdict
from itertools import permutations

from ..core.models import Anchor
from .chunking import LABEL, MATH, QED, SECTION

_RESULT = rf"(?:theorem|lemma|proposition|corollary|claim)\s+{LABEL}"
_SECTION_NUMBER = r"(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)"
_LOCATION = rf"(?:section|appendix)\s+({_SECTION_NUMBER})"
_PROOF_LOCATION = re.compile(
    rf"\b(?:we (?:prove|provide the proof of) ({_RESULT}) in {_LOCATION}(?=[.!?;]|$)"
    rf"|({_RESULT}),? (?:is )?proved in {_LOCATION}(?=[.!?,;]|$))",
    re.I,
)
_RESULT_LIST = rf"{_RESULT}(?:(?:,\s*(?:and\s+)?|\s+and\s+){_RESULT})*"
_SYNTHESIS = re.compile(
    rf"(?:^|(?<=[.!?])\s+)(?:In particular,\s+)?We (?:specialize|combine) (?P<input>{_RESULT_LIST})"
    rf"(?:\s+with\s+(?P<input2>[^;]{{1,180}}?))?"
    rf"(?: from section \d+(?:\.\d+)*)? to (?:prove|derive|obtain|establish) (?P<output>{_RESULT_LIST})"
    r"(?=[.!?](?:\s|$)|$)",
    re.I,
)
_HEDGE = re.compile(r"\b(?:not|if|would|could|might|only a sketch|attempt|conjecture)\b", re.I)
_RESULT_GROUP = rf"(?:theorems|lemmas|propositions|corollaries|claims)\s+{LABEL}(?:(?:,\s*(?:and\s+)?|\s+and\s+)(?:{_RESULT}|{LABEL}))*"
_ADJACENT_DERIVATION = re.compile(
    rf"^(?:(?:Finally,\s+)?(?:Putting together|Combining) (?P<group>{_RESULT_GROUP}|{_RESULT_LIST}) "
    r"(?:leads? us to|gives?|yields?) the following (?:fact|result|corollary)"
    rf"|(?:Finally,\s+)?by combining (?P<first>{_RESULT}) with (?P<second>{_RESULT}), "
    r"we (?:obtain|derive|establish) [^.?!]{6,140})\.$",
    re.I,
)
_CALCULATION_POINTER = re.compile(
    rf"\b(?:gives?|yields?|establish(?:es)?|prove[sd]?) (?:the )?(?:(?:headline|main) results? )?"
    rf"(?P<results>{_RESULT_GROUP})\.\s+"
    rf"We (?:present|give|carry out) (?:these|the) (?:calculations|derivations|proofs) in "
    rf"(?:section|appendix)\s+(?P<section>{_SECTION_NUMBER})\.(?=\s|$)",
    re.I,
)
_TOPIC = re.compile(rf"^{_RESULT}\s*\([^()]*?\bfor\s+([\w-]+(?:\s+[\w-]+){{0,5}})\)\.", re.I)
_CASE_START = re.compile(r"^(?:[•●]|\(\d+\)|\d+[.)])\s+")
_HEADER_PAREN = re.compile(rf"^{_RESULT}\s*\((?P<paren>[^()]{{4,350}})\)", re.I)
_FORMALIZATION_CUE = re.compile(
    r"\b(?:formalized|stated\s+formally|formally\s+stated|restated|proved|proven|established)\s+in\s+(?P<targets>[^;)]+)",
    re.I,
)
_DIRECT_IMPLICATION = re.compile(
    rf"(?:^|(?<=[.!?])\s+)(?:(?:We\s+note\s+that|Note\s+that|Observe\s+that|In\s+particular,)\s+)?"
    rf"(?P<input>{_RESULT_GROUP}|{_RESULT_LIST})\s+"
    r"(?:(?:immediately|directly|also|straightforwardly|readily)\s+){0,2}"
    r"(?:implies?|proves?|establishes?|yields?)\s+"
    rf"(?:the\s+[^.;]{{1,90}}?\b(?:of|in)\s+)?(?P<output>{_RESULT_GROUP}|{_RESULT_LIST})(?=\s|[.,;:)]|$)",
    re.I,
)
_ANAPHORIC_IMPLICATION = re.compile(
    r"^(?:It|This)\s+(?:(?:also|immediately|directly|straightforwardly|readily)\s+){1,2}"
    r"(?:proves?|implies?|establishes?|yields?)\s+"
    rf"(?:the\s+[^.;]{{1,90}}?\b(?:of|in)\s+)?(?P<output>{_RESULT_GROUP}|{_RESULT_LIST})(?=\s|[.,;:)]|$)",
    re.I,
)
_TOGETHER_COMPOSITION = re.compile(
    rf"^Together\s+with\s+(?:the\s+[^,]{{1,70}}?\s+)?(?P<input>{_RESULT_GROUP}|{_RESULT_LIST}),\s*"
    r"(?:this|these)\s+(?:(?:immediately|directly)\s+)?(?:proves?|implies?|establishes?|completes?\s+the\s+proof\s+of)\s+"
    rf"(?:(?:the|our|this|a|an)\s+[^.;]{{0,110}}?\s+)?\(?(?P<output>{_RESULT_GROUP}|{_RESULT_LIST})\)?(?=\s|[.,;:)]|$)",
    re.I,
)
_COMPLETES_PROOF = re.compile(
    rf"\b(?:(?:This|Which)\s+(?:completes|concludes|finishes)\s+the\s+proof\s+of|proving)\s+(?P<done>{_RESULT_LIST})(?=\s|[.,;:)]|$)",
    re.I,
)


def statement_parts(unit):
    """Take whole source blocks through the first completed statement paragraph."""
    parts = []
    for part in unit.parts[:12]:
        parts.append(part)
        if part["quote"].endswith((".", "!", "?")):
            # A number followed by a period can be a heading on its own.
            if re.fullmatch(rf"{_RESULT}\.", part["quote"], re.I):
                continue
            return parts
    # A display equation can lose its final punctuation in the PDF text layer.
    return parts if len(parts) == len(unit.parts) else []


def result_copies(units):
    """Group repeated statements only when their PDF wording and notation agree."""
    groups = defaultdict(list)
    for unit in units:
        if unit.role not in MATH or not unit.label:
            continue
        parts = statement_parts(unit)
        if not parts:
            continue
        text = " ".join(" ".join(p["quote"].split()) for p in parts)
        if len(text) >= 45:
            groups[(unit.role, unit.label.lower(), text)].append(unit)
    copies = {group[0].id: group for group in groups.values() if len(group) > 1}
    return copies, {unit.id: key for key, group in copies.items() for unit in group}


def proof_locations(passages, units, copies):
    """Require both an explicit proof locator and the matching restatement at its destination."""
    sections = defaultdict(list)
    restatements = defaultdict(list)
    bibliography = set()
    for unit in units:
        if unit.role == "bibliography":
            bibliography.update(p["ordinal"] for p in unit.parts)
        elif unit.role == "section" and (heading := SECTION.fullmatch(unit.text)):
            sections[heading["number"].lower()].append(unit)
    for key, group in copies.items():
        for unit in group[1:]:
            restatements[(unit.role, unit.label.lower())].append((key, unit))
    locations = defaultdict(dict)
    for ordinal, passage in enumerate(passages):
        if ordinal in bibliography:
            continue
        text = passage["text"]
        for match in _PROOF_LOCATION.finditer(text):
            before = text[: match.start()]
            if _HEDGE.search(before[-55:]) or before.rfind("[") > before.rfind("]"):
                continue
            active, location, passive, passive_location = match.groups()
            kind, label = (active or passive).lower().split()
            number = (location or passive_location).lower()
            candidates = [
                (key, unit, section)
                for key, unit in restatements[kind, label]
                for section in sections[number]
                if unit.section == section.text
                and 0 < unit.parts[0]["ordinal"] - section.parts[0]["ordinal"] <= 8
                and not section.parts[0]["ordinal"] <= ordinal <= unit.parts[0]["ordinal"]
            ]
            if len(candidates) != 1:
                continue
            key, unit, section = candidates[0]
            continuation = unit.parts[len(statement_parts(unit)) :]
            if not continuation:
                continue
            first = continuation[0]["quote"]
            # A restatement followed by a pointer or a sketch is insufficient.
            if (
                len(first) < 60
                or _HEDGE.search(first[:60])
                or not re.search(
                    r"\b(?:choose|algorithm|construct|apply|define|let|assume|consider|suppose|take)\b",
                    first,
                    re.I,
                )
            ):
                continue
            heading = section.anchors()[0]
            locator = Anchor(passage_id=passage["id"], quote=match[0])
            arguments = [Anchor(passage_id=p["passage_id"], quote=p["quote"]) for p in continuation[:4]]
            locations[key].setdefault(section.id, (key, unit, number.upper(), heading, locator, arguments))
    for matches in locations.values():
        if len(matches) == 1:
            yield next(iter(matches.values()))


def syntheses(units):
    """Find explicit author statements that derive named results from named inputs."""
    for unit in units:
        if unit.role not in ("paragraph", *MATH):
            continue
        offset = 0
        for part in unit.parts:
            for m in _SYNTHESIS.finditer(part["quote"]):
                anchor = unit.anchors(offset + m.start(), offset + m.end())
                premises = f"{m['input']} {m['input2']}" if m["input2"] else m["input"]
                yield unit, offset + m.start(), m[0].strip(), anchor, premises, m["output"]
            offset += len(part["quote"]) + 1


def adjacent_derivations(passages, units):
    """Resolve an explicit combination followed immediately by a labeled result."""
    for unit in units:
        if unit.role not in MATH or not unit.label:
            continue
        part = unit.parts[0]
        ordinal = part["ordinal"]
        if not ordinal or part["start"] != 0:
            continue
        previous = passages[ordinal - 1]
        if unit.page - previous["page"] > 1:
            continue
        text = previous["text"].strip()
        match = _ADJACENT_DERIVATION.fullmatch(text)
        if match and not _HEDGE.search(text):
            inputs = match["group"] or f"{match['first']} and {match['second']}"
            yield unit, text, [Anchor(passage_id=previous["id"], quote=text), *unit.anchors()[:1]], inputs


def calculation_pointers(units):
    """Find named outcomes followed by a separate calculation locator."""
    for unit in units:
        if unit.role not in ("paragraph", *MATH):
            continue
        for part in unit.parts:
            text = part["quote"]
            for match in _CALCULATION_POINTER.finditer(text):
                left = text[: match.start()]
                # Evidence must be local, affirmative prose, with a short leading clause.
                boundary = max(left.rfind(". "), left.rfind("? "), left.rfind("! "))
                start = boundary + 2 if boundary >= 0 else 0
                if match.start() - start > 280 or _HEDGE.search(text[start : match.end()]):
                    continue
                if left.rfind("[") > left.rfind("]"):
                    continue
                yield (
                    unit,
                    part["ordinal"],
                    match["results"],
                    match["section"].lower(),
                    Anchor(
                        passage_id=part["passage_id"],
                        quote=text[start : match.end()],
                    ),
                )


def match_calculation_results(outputs, results):
    """Constrain a group by named topics and distinct, corresponding multi-part statements."""
    if not 2 <= len(outputs) == len(results) <= 4:
        return None
    topics = [_TOPIC.match(unit.parts[0]["quote"]) for unit in outputs]
    if any(topic is None for topic in topics):
        return None
    patterns = [re.compile(rf"(?<!\w){re.escape(topic[1])}(?!\w)", re.I) for topic in topics]
    if len({pattern.pattern.lower() for pattern in patterns}) != len(outputs):
        return None
    counts = {unit.id: len(calculation_cases(unit)) for unit in [*outputs, *results]}
    matches = [
        order
        for order in permutations(results)
        if all(
            counts[out.id] >= 2
            and counts[out.id] == counts[result.id]
            and pattern.search(result.parts[0]["quote"])
            for out, result, pattern in zip(outputs, order, patterns)
        )
    ]
    return matches[0] if len(matches) == 1 else None


def calculation_cases(unit):
    return [
        Anchor(passage_id=part["passage_id"], quote=part["quote"])
        for part in unit.parts[1:16]
        if _CASE_START.match(part["quote"])
    ]


def formalizations(units):
    """Find parenthetical formalization, informal-statement, and restatement pointers in result headings."""
    guard = re.compile(r"\b(?:not|never|without|except|similar to|unlike)\b", re.I)
    ext_guard = re.compile(r"(?:\[|\bRef\.|\badapted\s+from\b|\bfrom\s+)", re.I)
    informal_cue = re.compile(
        r"\binformal\b[^;)]*(?:[;,]\s*|\s+)(?:see(?:\s+also)?|statement\s+of|version\s+of)\s+(?P<targets>[^;)]+)"
        r"|\binformal\s+(?:statement|version)\s+of\s+(?P<targets2>[^,;)]+)",
        re.I,
    )
    formal_of_cue = re.compile(r"\bformal\s+(?:statement|version)\s+of\s+(?P<targets>[^,;)]+)", re.I)
    leading_result = re.compile(rf"^\s*(?P<targets>{_RESULT})\s*(?:,|$)", re.I)

    for unit in units:
        if unit.role not in MATH or not unit.label:
            continue
        header_match = _HEADER_PAREN.match(unit.text[:400])
        if not header_match:
            continue
        paren = header_match["paren"]
        if _HEDGE.search(paren) or guard.search(paren):
            continue
        anchors = unit.anchors(0, header_match.end())
        if not anchors:
            continue
        if cue := _FORMALIZATION_CUE.search(paren):
            if re.search(r"\bsee\s+also\b", paren, re.I):
                continue
            targets = cue["targets"].strip()
            if targets and not ("[" in targets and targets.rfind("[") >= 0):
                yield unit, targets, anchors, False
        elif m_inf := informal_cue.search(paren):
            targets = (m_inf["targets"] or m_inf["targets2"] or "").strip()
            if targets and "[" not in targets:
                yield unit, targets, anchors, False
        elif m_form := formal_of_cue.search(paren):
            targets = m_form["targets"].strip()
            if targets and "[" not in targets:
                yield unit, targets, anchors, True
        elif not re.search(r"\bsee\s+also\b", paren, re.I) and not ext_guard.search(paren):
            if m_lead := leading_result.match(paren):
                yield unit, m_lead["targets"].strip(), anchors, False


_APPENDIX_PROOF_PTR = re.compile(
    rf"The\s+(?:full\s+|complete\s+)?proof\s+of\s+(?P<goal>{_RESULT})\s+is\s+"
    r"(?:given|presented|provided|deferred)\s+in\s+(?:the\s+)?(?:Appendix|Section)[^.;]*?;\s*"
    r"(?:see|specifically)\s+(?P<targets>[^.]+)",
    re.I,
)
_INLINE_PROSE_PROOF = re.compile(
    rf"^We\s+(?:now\s+)?prove\s+(?P<goal>{_RESULT})(?!\s+in\s+(?:Section|Appendix)\b)",
    re.I,
)


def appendix_proof_pointers(units, nlp_sentences, *, canonical=None):
    """Find sentences pointing from a main theorem to supporting appendix results."""
    canonical = canonical or {}
    guard = re.compile(r"\b(?:not|never|without|unlike|similar to)\b", re.I)
    for unit in units:
        if unit.role in ("section", "bibliography") or canonical.get(unit.id, unit.id) != unit.id:
            continue
        for sentence in nlp_sentences.get(unit.id, []):
            text = sentence["text"].strip()
            if (
                not text
                or sentence["negated"]
                or sentence["future"]
                or sentence["contrast"]
                or _HEDGE.search(text)
                or guard.search(text)
            ):
                continue
            if match := _APPENDIX_PROOF_PTR.search(text):
                anchors = unit.anchors(sentence["start"], sentence["end"])
                if anchors and "[" not in match["targets"]:
                    yield (
                        unit,
                        match["goal"].strip(),
                        match["targets"].strip(),
                        anchors,
                        "The paper points to these formal results for the full proof of the main theorem",
                    )


def inline_prose_proofs(units, *, canonical=None):
    """Find paragraph units opening with an inline proof narrative ('We prove Theorem X ...')."""
    canonical = canonical or {}
    guard = re.compile(r"\b(?:not|never|without)\b", re.I)
    for unit in units:
        if unit.role != "paragraph" or canonical.get(unit.id, unit.id) != unit.id or len(unit.text) < 120:
            continue
        head = unit.text[:140]
        if _HEDGE.search(head) or guard.search(head):
            continue
        if match := _INLINE_PROSE_PROOF.match(head):
            if "[" in head[: match.end()]:
                continue
            anchors = unit.anchors()[:4]
            if anchors:
                yield unit, match["goal"].strip(), anchors


def implication_links(units, nlp_sentences, *, canonical=None):
    """Find explicit prose implications, anaphoric continuations, and compositions."""
    canonical = canonical or {}
    guard = re.compile(r"\b(?:not|never|without|unlike|similar to|see also|analogous to)\b", re.I)
    prev_completed = None
    prev_completed_unit = None

    for unit in units:
        if unit.role in ("section", "bibliography"):
            if unit.role == "bibliography":
                prev_completed = None
                prev_completed_unit = None
            continue
        if canonical.get(unit.id, unit.id) != unit.id:
            continue
        bounded_parts = statement_parts(unit) if unit.role == "definition" else []
        statement_end = len(" ".join(p["quote"] for p in bounded_parts)) if bounded_parts else None
        prev_implication = None
        if prev_completed_unit is not None and (
            prev_completed_unit.scope != unit.scope or unit.page - prev_completed_unit.page > 1
        ):
            prev_completed = None

        for idx, sentence in enumerate(nlp_sentences.get(unit.id, [])):
            if statement_end is not None and sentence["end"] > statement_end:
                continue
            text = sentence["text"].strip()
            if text and QED.fullmatch(text.rstrip(" .")):
                continue
            if (
                not text
                or sentence["negated"]
                or sentence["future"]
                or sentence["contrast"]
                or guard.search(text)
            ):
                prev_implication = None
                prev_completed = None
                continue
            anchors = unit.anchors(sentence["start"], sentence["end"])
            if not anchors:
                prev_implication = None
                prev_completed = None
                continue

            matched_step = False
            if together := _TOGETHER_COMPOSITION.match(text):
                if not _HEDGE.search(together[0]):
                    combined_inputs = (
                        f"{prev_completed[0]} and {together['input']}"
                        if prev_completed
                        else together["input"]
                    )
                    ev = (prev_completed[1] + anchors) if prev_completed else anchors
                    yield (
                        unit,
                        combined_inputs,
                        together["output"],
                        ev,
                        "Source states that combining these results proves or completes the proof of this conclusion",
                    )
                    prev_implication = None
                    prev_completed = None
                    matched_step = True
            elif prev_implication and (anaphoric := _ANAPHORIC_IMPLICATION.match(text)):
                if not _HEDGE.search(anaphoric[0]):
                    prev_in, prev_anchors = prev_implication
                    yield (
                        unit,
                        prev_in,
                        anaphoric["output"],
                        prev_anchors + anchors,
                        "Anaphoric continuation stating the same preceding result also proves or implies this conclusion",
                    )
                    prev_completed = (prev_in, prev_anchors + anchors)
                    prev_completed_unit = unit
                    matched_step = True
            elif direct := _DIRECT_IMPLICATION.search(text):
                check_slice = text[max(0, direct.start() - 40) : direct.end()]
                left = text[: direct.start()]
                if not _HEDGE.search(check_slice) and left.rfind("[") <= left.rfind("]"):
                    in_str = direct["input"]
                    yield (
                        unit,
                        in_str,
                        direct["output"],
                        anchors,
                        "Explicit source statement that the input result proves or implies the conclusion",
                    )
                    prev_implication = (in_str, anchors)
                    prev_completed = (in_str, anchors)
                    prev_completed_unit = unit
                    matched_step = True

            if not matched_step:
                prev_implication = None
                if (comp := _COMPLETES_PROOF.search(text)) and not _HEDGE.search(text):
                    prev_completed = (comp["done"], anchors)
                    prev_completed_unit = unit
                else:
                    prev_completed = None
