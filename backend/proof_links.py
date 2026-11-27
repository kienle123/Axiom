"""Text evidence for proofs and derivations placed away from their statements."""

import re
from collections import defaultdict
from itertools import permutations

from .chunking import LABEL, MATH, SECTION
from .models import Anchor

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
    rf"(?:^|(?<=[.!?])\s+)We (?:specialize|combine) (?P<input>{_RESULT_LIST})"
    rf"(?: from section \d+(?:\.\d+)*)? to (?:prove|derive|obtain) (?P<output>{_RESULT_LIST})"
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
                yield unit, offset + m.start(), m[0].strip(), anchor, m["input"], m["output"]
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
