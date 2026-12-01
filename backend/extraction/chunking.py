"""Source-preserving structural units and bounded retrieval children."""

import hashlib
import re
from dataclasses import asdict, dataclass, field

from ..core.models import Anchor

CHUNK_VERSION = "structural-chunks-v9"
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
ROMAN_SECTION = re.compile(
    r"^(?P<roman>I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII)\.\s+(?P<title>[A-Z][^=≤≥]{2,95})(?<![.!?;])$"
)
_SECTION_PROSE_LEAD = re.compile(
    r"^(?:Let|For|Assume|Suppose|Define|Choose|Set|Fix|Consider|Note|Observe|Recall|Lift|Update|Output|Send|Given|Write|Take|Check|Verify|Apply|We|It|This|There|Their|Here|Then|Thus|Hence|Im|Re)\b"
)
_SECTION_DANGLING_END = re.compile(
    r"\b(?:is|are|be|of|the|a|an|to|for|with|and|or|so|if|then|hence|thus)$", re.I
)
_SECTION_MATH_CHARS = re.compile(r"[∈∉⊆⊂∪∩←→↦⟨⟩∀∃∑∏∞αβγδεζηθλμπρστφψω√±×·/\\^_{}<>]")


def _is_valid_section_heading(
    text: str, title: str, *, is_appendix: bool = False, in_proof: bool = False
) -> bool:
    if re.search(r"\s+\d{1,3}$", text):
        return False
    if re.search(r"[.!?]\s+[A-Z]", title):
        return False
    if _SECTION_MATH_CHARS.search(title):
        return False
    if _SECTION_PROSE_LEAD.match(title) or _SECTION_DANGLING_END.search(title):
        return False
    if in_proof and not is_appendix and (len(title) > 65 or "," in title or "(" in title or ")" in title):
        return False
    return True


EQUATION_END = re.compile(rf"(?s)^(.{{8,}})\(({LABEL})\)\s*[,.;]?$")
QED = re.compile(r"■|□|∎|\bQED\b|\bQ\.E\.D\.\b")
REFERENCE_ENTRY = re.compile(r"^\[(?:\d+|[A-Z][\w+.-]*\d{2}[a-z]?)\]\s+[A-Z].{10,}\b(?:19|20)\d{2}\b")
NUMBERED_REFERENCE_ENTRY = re.compile(
    r"^\d{1,3}\.\s+[A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F'\-]+,\s+[A-Z]\..{10,}\b(?:18|19|20)\d{2}\b"
)
ARXIV_STAMP = re.compile(
    r"^arXiv:\d{4}\.\d{4,5}(?:v\d+)?(?:\s+\[[^\]]+\])?(?:\s+\d{1,2}\s+[A-Z][a-z]+\s+\d{4})?$", re.I
)
FIGURE_CAPTION = re.compile(
    r"^(?P<prefix>(?:Extended\s+Data|Supplementary)\s+)?"
    r"(?P<kind>FIG\.?|Figure|TABLE|Table)\s+"
    r"(?P<label>(?:S|ED)?\d+[a-z]?)(?:\s*[.:—]|\s+[A-Z])",
    re.I,
)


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
    roman_sections = False
    seen_appendix_or_bib = False
    max_appendix = None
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
        if not text.strip() or text.strip().isdigit() or ARXIV_STAMP.fullmatch(text.strip()):
            continue
        if (
            scope != "bibliography"
            and ordinal + 1 < len(passages)
            and (
                (REFERENCE_ENTRY.match(text) and REFERENCE_ENTRY.match(passages[ordinal + 1]["text"]))
                or (
                    ordinal >= len(passages) // 2
                    and NUMBERED_REFERENCE_ENTRY.match(text)
                    and NUMBERED_REFERENCE_ENTRY.match(passages[ordinal + 1]["text"])
                )
            )
        ):
            flush()
            scope = "bibliography"
            seen_appendix_or_bib = True
            section = "References"
        stripped = text.strip()
        if current and current.role in ("figure", "table"):
            ends_sentence = current.text.rstrip().endswith((".", "!", "?"))
            is_panel_cont = bool(
                re.match(r"^\([b-h]\)\s", stripped)
                or re.match(
                    r"^(?:Error\s+bars|Note\s+that|Inset|Scale\s+bar|Dotted\s+lines?)\b", stripped, re.I
                )
            )
            if p["page"] != current.page or (ends_sentence and not is_panel_cont):
                flush()
        fig_cap = FIGURE_CAPTION.match(stripped) if scope != "bibliography" else None
        if fig_cap:
            prefix = (fig_cap["prefix"] or "").strip().lower()
            cap_role = "table" if fig_cap["kind"].lower().startswith("tab") else "figure"
            cap_label = fig_cap["label"].upper()
            if "extended" in prefix and not cap_label.startswith("ED"):
                cap_label = f"ED{cap_label}"
            elif "supplementary" in prefix and not cap_label.startswith("S"):
                cap_label = f"S{cap_label}"
            begin(cap_role, cap_label)
            append(p, 0, len(text))
            continue
        roman_heading = (
            ROMAN_SECTION.fullmatch(stripped)
            if len(text) < 110 and not EQUATION_END.fullmatch(stripped)
            else None
        )
        if roman_heading and not _is_valid_section_heading(
            stripped,
            roman_heading["title"],
            is_appendix=False,
            in_proof=bool(current and current.role == "proof"),
        ):
            roman_heading = None
        if roman_heading:
            flush()
            section = stripped
            roman_sections = True
            if scope != "bibliography":
                scope = "main"
            begin("section")
            append(p, 0, len(text))
            flush()
            continue
        heading = None if EQUATION_END.fullmatch(stripped) else SECTION.fullmatch(stripped)
        if heading:
            explicit_app = bool(heading["appendix"]) or bool(re.search(r"\bappendix\b", stripped, re.I))
            if not _is_valid_section_heading(
                stripped,
                heading["title"],
                is_appendix=explicit_app,
                in_proof=bool(current and current.role == "proof"),
            ):
                heading = None
        if len(text) < 110 and (
            heading
            or stripped.lower()
            in (
                "references",
                "bibliography",
                "abstract",
                "introduction",
                "results",
                "discussion",
                "results and discussion",
                "methods",
                "materials and methods",
                "experimental setup",
                "extended data",
                "acknowledgements",
                "acknowledgments",
                "conclusion",
                "conclusions",
                "appendix",
                "supplementary information",
                "supplementary material",
            )
        ):
            flush()
            section = stripped
            if re.match(r"(?i)^(references|bibliography)$", section):
                scope = "bibliography"
                seen_appendix_or_bib = True
            elif re.match(r"(?i)^(acknowledg(?:e)?ments)$", section):
                scope = "bibliography"
                seen_appendix_or_bib = True
            elif re.match(r"(?i)^(methods|materials and methods|extended data)$", section):
                scope = "methods"
            elif re.match(r"(?i)^(appendix|supplementary)", section) or (
                heading and (heading["appendix"] or re.search(r"\bappendix\b", section, re.I))
            ):
                seen_appendix_or_bib = True
                scope = heading["number"][0] if heading and heading["number"][0].isalpha() else "appendix"
                if len(scope) == 1 and scope.isalpha():
                    max_appendix = (
                        scope if max_appendix is None or ord(scope) > ord(max_appendix) else max_appendix
                    )
            elif heading and heading["number"][0].isalpha():
                letter = heading["number"][0]
                if roman_sections and not seen_appendix_or_bib:
                    scope = "main"
                elif (
                    seen_appendix_or_bib
                    or letter == "A"
                    or (max_appendix and ord(letter) <= ord(max_appendix) + 1)
                ) and (
                    letter not in ("I", "V", "X") or (max_appendix and ord(letter) == ord(max_appendix) + 1)
                ):
                    scope = letter
                    max_appendix = (
                        letter if max_appendix is None or ord(letter) > ord(max_appendix) else max_appendix
                    )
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
                r"^(?:This result follows|It is |It might |We now |We combine |We specialize |We note that |In particular,|Together with |Here, we |Next, we |Finally,|To compare |For completeness,|The use of |The proof of |To remind the reader|As the |Following the |If this conjecture )",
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
                if tail.lstrip().startswith("(") and re.match(
                    r"\s*\([^)]*\)\s*(?:(?:then|also|immediately|directly|therefore|thus|hence)\s+)?(?:implies?|gives?|yields?|shows?|proves?|establishes?|guarantees?|applies|holds|bounds?|tells|states|asserts|provides|enables?|is|are|can|will|does|has|have)\b",
                    tail,
                    re.I,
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
    downgraded = set()
    for idx, unit in enumerate(units):
        if unit.role != "proof" or not unit.goal or len(unit.text) >= 180 or QED.search(unit.text):
            continue
        checked = 0
        for nxt in units[idx + 1 :]:
            if nxt.role == "section":
                continue
            checked += 1
            if (
                nxt.role == "proof"
                and nxt.scope == unit.scope
                and nxt.page - unit.page <= 1
                and nxt.goal_kind == unit.goal_kind
                and (nxt.goal or "").lower() == unit.goal.lower()
                and nxt.extra_goals == unit.extra_goals
            ):
                unit.role = "paragraph"
                unit.label = ""
                unit.goal = None
                unit.goal_kind = None
                unit.extra_goals = []
                downgraded.add(id(unit))
                break
            if checked >= 2:
                break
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
        if id(proof) not in downgraded:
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
                half = offset + max_chars // 2
                segment = text[half:end]
                sent_matches = list(re.finditer(r"[.!?]\s+(?=[A-Z0-9(\[])", segment))
                if sent_matches:
                    end = half + sent_matches[-1].start() + 1
                else:
                    boundary = text.rfind(" ", half, end)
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
