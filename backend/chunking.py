"""Source-preserving structural units and bounded retrieval children."""

import hashlib
import re
from dataclasses import asdict, dataclass, field

from .models import Anchor

CHUNK_VERSION = "structural-chunks-v6"
LABEL = r"(?:\d+(?:\.\d+)*[a-z]?|[A-Z]\d+(?:\.\d+)*[a-z]?|[A-Z](?:\.\d+)*)"
_RESULT_KIND = r"Theorems?|Lemmas?|Propositions?|Corollar(?:y|ies)|Claims?"
MATH = {"theorem", "lemma", "proposition", "corollary", "claim"}
# Definitions require a source heading boundary, never just an inline citation.
HEADING = re.compile(
    r"(?:^|(?<=[.!?])\s+)(?P<role>Theorem|Lemma|Proposition|Corollary|Claim|Conjecture|Definition|Assumption|Proof|Derivation|Experiment|Equation)\b"
    rf"(?:\s+(?:of|for)\s+(?P<goal_kind>{_RESULT_KIND})\s*)?"
    r"(?:\s*\(?(?P<label>" + LABEL + r")\)?)?"
    rf"(?(goal_kind)(?P<extra_labels>(?:\s*(?:,|and|&)\s*(?:(?:{_RESULT_KIND})\s+)?\(?" + LABEL + r"\)?)*))",
    re.M,
)


def _normalize_result_kind(kind: str) -> str:
    lowered = kind.lower()
    return "corollary" if lowered == "corollaries" else lowered.rstrip("s")


SECTION = re.compile(
    r"^(?:(?P<appendix>Appendix)\s+(?=[A-Z]\b))?(?P<number>\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)"
    r"(?(appendix):?\s+|\.?\s+)(?P<title>[A-Z][A-Za-z][^=≤≥]{3,95})(?<![.!?;])$"
)
EQUATION_END = re.compile(rf"(?s)^(.{{8,}})\(({LABEL})\)\s*[,.;]?$")
QED = re.compile(r"■|□|∎|\bQED\b|\bQ\.E\.D\.\b")
REFERENCE_ENTRY = re.compile(r"^\[(?:\d+|[A-Z][\w+.-]*\d{2}[a-z]?)\]\s+[A-Z].{10,}\b(?:19|20)\d{2}\b")


@dataclass
class Unit:
    id: str
    role: str
    label: str = ""
    section: str = ""
    scope: str = "main"
    parts: list = field(default_factory=list)
    goal: str | None = None
    goal_kind: str | None = None
    incomplete: bool = False
    goal_unit_id: str | None = None
    extra_goals: list = field(default_factory=list)

    @property
    def text(self):
        return " ".join(p["quote"] for p in self.parts)

    @property
    def page(self):
        return self.parts[0]["page"] if self.parts else 0

    def anchors(self, start=0, end=None):
        end = len(self.text) if end is None else end
        offset = 0
        output = []
        for part in self.parts:
            text = part["quote"]
            left = max(0, start - offset)
            right = min(len(text), end - offset)
            if right > left:
                quote = text[left:right].strip()
                if quote:
                    output.append(Anchor(passage_id=part["passage_id"], quote=quote))
            offset += len(text) + 1
        return output

    def record(self):
        return {**asdict(self), "text": self.text, "page": self.page}


def structural_units(passages):
    units = []
    current = None
    section = ""
    scope = "main"
    diagnostics = []
    adjacent_goals = []

    def flush():
        nonlocal current
        if current and current.parts:
            units.append(current)
        current = None

    def begin(role, label="", goal=None, goal_kind=None, extra_goals=None):
        nonlocal current
        flush()
        current = Unit(
            "", role, label, section, scope, goal=goal, goal_kind=goal_kind, extra_goals=extra_goals or []
        )
        return current

    def append(p, start, end):
        nonlocal current
        text = p["text"][start:end]
        trim = len(text) - len(text.lstrip())
        quote = text.strip()
        if not quote:
            return
        if current is None:
            begin("paragraph")
        current.parts.append(
            {
                "passage_id": p["id"],
                "page": p["page"],
                "start": start + trim,
                "end": start + trim + len(quote),
                "quote": quote,
                "ordinal": p["_ordinal"],
            }
        )

    for ordinal, original in enumerate(passages):
        p = {**original, "_ordinal": ordinal}
        text = p["text"]
        if not text.strip() or text.strip().isdigit():
            continue
        if (
            scope != "bibliography"
            and ordinal + 1 < len(passages)
            and REFERENCE_ENTRY.match(text)
            and REFERENCE_ENTRY.match(passages[ordinal + 1]["text"])
        ):
            flush()
            scope = "bibliography"
            section = "References"
        heading = None if EQUATION_END.fullmatch(text.strip()) else SECTION.fullmatch(text.strip())
        if len(text) < 110 and (
            heading
            or text.strip().lower()
            in (
                "references",
                "bibliography",
                "abstract",
                "conclusion",
                "conclusions",
                "appendix",
                "supplementary information",
            )
        ):
            flush()
            section = text.strip()
            if re.match(r"(?i)^(references|bibliography)$", section):
                scope = "bibliography"
            elif re.match(r"(?i)^(appendix|supplementary)", section) or (
                heading and heading["number"][0].isalpha()
            ):
                scope = heading["number"][0] if heading else "appendix"
            begin("section")
            append(p, 0, len(text))
            flush()
            continue
        if scope == "bibliography":
            begin("bibliography")
            append(p, 0, len(text))
            flush()
            continue
        if (
            current
            and current.role in MATH | {"conjecture"}
            and re.match(
                r"^(?:This result follows|It is |It might |We now |To compare |For completeness,|The use of |The proof of |To remind the reader|As the |Following the |If this conjecture )",
                text,
            )
            and current.text.rstrip().endswith((".", ")"))
        ):
            flush()
        matches = []
        for m in HEADING.finditer(text):
            role = m["role"].lower()
            label = m["label"]
            tail = text[m.end() :]
            if role not in ("proof", "derivation", "experiment"):
                if not label or not re.match(
                    r"\s*(?:[.:—]|\(|(?:Let|For|Suppose|If|Assume|Every|There|The|Denote|With)\b)", tail
                ):
                    continue
                if m.start() and not tail.strip(" .:—"):
                    continue
            elif not re.match(r"\s*(?:[.:—]|$)", tail):
                continue
            matches.append(m)
        cursor = 0
        for m in matches:
            if m.start() > cursor:
                append(p, cursor, m.start())
            role = m["role"].lower()
            label = m["label"] or ""
            goal = label if m["goal_kind"] else None
            goal_kind = _normalize_result_kind(m["goal_kind"]) if m["goal_kind"] else None
            extra_goals = []
            if role == "proof" and goal_kind and m["extra_labels"]:
                for em in re.finditer(
                    rf"(?:(?P<kind>{_RESULT_KIND})\s+)?\(?(?P<label>{LABEL})\)?", m["extra_labels"], re.I
                ):
                    extra_kind = _normalize_result_kind(em["kind"]) if em["kind"] else goal_kind
                    extra_goals.append([extra_kind, em["label"]])
            adjacent = (
                current
                if role == "proof" and not m["goal_kind"] and current and current.role in MATH
                else None
            )
            if adjacent:
                goal = adjacent.label
                goal_kind = adjacent.role
            unit = begin(role, "" if role == "proof" else label, goal, goal_kind, extra_goals)
            if adjacent and p["page"] - adjacent.page <= 1:
                adjacent_goals.append((unit, adjacent))
            cursor = m.start()
            # Next source boundary is handled by the following match.
            following = next((n.start() for n in matches if n.start() > m.start()), len(text))
            append(p, cursor, following)
            cursor = following
            if role == "proof" and QED.search(text[m.start() : following]):
                flush()
        if not matches:
            if current and current.role in ("paragraph", "section") and len(current.text) + len(text) > 1800:
                flush()
            append(p, 0, len(text))
            if current and current.role == "proof" and QED.search(text):
                flush()
    flush()
    for unit in units:
        token = "|".join(f"{p['passage_id']}:{p['start']}:{p['end']}" for p in unit.parts)
        unit.id = hashlib.sha256((CHUNK_VERSION + unit.role + token).encode()).hexdigest()[:24]
        unit.incomplete = unit.role == "proof" and not QED.search(unit.text)
        if unit.role in MATH and unit.text.rstrip().endswith((":", "the following")):
            diagnostics.append(
                {
                    "kind": "possibly_incomplete_statement",
                    "unit_id": unit.id,
                    "message": "The statement ends before its result; inspect equation/layout continuation.",
                    "anchors": [a.model_dump() for a in unit.anchors()[:2]],
                }
            )
    for proof, result in adjacent_goals:
        proof.goal_unit_id = result.id
    nested = []
    for parent in units:
        if parent.role in ("bibliography", "section", "equation"):
            continue
        for part in parent.parts:
            match = EQUATION_END.fullmatch(part["quote"])
            if match and re.search(r"[=≤≥≜∑→]", match[1]):
                identity = hashlib.sha256((parent.id + part["passage_id"] + match[2]).encode()).hexdigest()[
                    :24
                ]
                nested.append(
                    Unit(identity, "equation", match[2], parent.section, parent.scope, [part.copy()])
                )
    return units + nested, diagnostics


def retrieval_chunks(units, max_chars=2400):
    chunks = []
    for unit in units:
        offset = 0
        text = unit.text
        while offset < len(text):
            end = min(offset + max_chars, len(text))
            if end < len(text):
                boundary = text.rfind(" ", offset + max_chars // 2, end)
                if boundary > offset:
                    end = boundary
            body = text[offset:end]
            identity = hashlib.sha256(f"{unit.id}:{offset}:{end}".encode()).hexdigest()[:24]
            chunks.append(
                {
                    "id": identity,
                    "unit_id": unit.id,
                    "role": unit.role,
                    "label": unit.label,
                    "scope": unit.scope,
                    "section": unit.section,
                    "text": body,
                    "page": unit.page,
                    "start": offset,
                    "end": end,
                    "anchors": [a.model_dump() for a in unit.anchors(offset, end)],
                }
            )
            offset = end
            while offset < len(text) and text[offset].isspace():
                offset += 1
    return chunks
