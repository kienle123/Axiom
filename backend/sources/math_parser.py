"""Read arXiv's LaTeXML structure and presentation MathML without executing HTML/TeX."""

import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser

VERSION = "source-math-v1"


@dataclass
class Element:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def has(self, cls):
        return cls in self.attrs.get("class", "").split()


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Element("root")
        self.stack = [self.root]
        self.count = 0

    def handle_starttag(self, tag, attrs):
        self.count += 1
        if self.count > 200000:
            raise ValueError("Source HTML is too complex")
        if len(self.stack) > 256:
            raise ValueError("Source HTML nesting exceeds the limit")
        node = Element(tag, dict(attrs))
        self.stack[-1].children.append(node)
        if tag not in ("meta", "link", "img", "br", "hr", "input", "source", "wbr"):
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def descendants(node):
    for child in node.children:
        if isinstance(child, Element):
            yield child
            yield from descendants(child)


def plain(node):
    if isinstance(node, str):
        return node
    if node.tag in ("script", "style", "annotation", "annotation-xml", "nav"):
        return ""
    return "".join(plain(c) for c in node.children)


def escape_text(text):
    return "".join(
        {
            "\\": r"\textbackslash{}",
            "{": r"\{",
            "}": r"\}",
            "%": r"\%",
            "$": r"\$",
            "#": r"\#",
            "&": r"\&",
            "_": r"\_",
            "^": r"\textasciicircum{}",
            "~": r"\textasciitilde{}",
        }.get(c, c)
        for c in text
    )


SYMBOLS = {
    "\u2061": "",
    "\u2062": "",
    "\u200b": "",
    "\u2063": ",",
    "\u00a0": r"\,",
    "−": "-",
    "∑": r"\sum ",
    "∏": r"\prod ",
    "∫": r"\int ",
    "∮": r"\oint ",
    "⋃": r"\bigcup ",
    "⋂": r"\bigcap ",
    "⋁": r"\bigvee ",
    "⋀": r"\bigwedge ",
    "∥": r"\Vert ",
    "‖": r"\Vert ",
    "|": "|",
    "{": r"\{",
    "}": r"\}",
    "&": r"\&",
    "%": r"\%",
    "#": r"\#",
    "_": r"\_",
    "\\": r"\backslash ",
    "∂": r"\partial ",
    "∞": r"\infty ",
    "…": r"\ldots ",
    "⋯": r"\cdots ",
    "⋮": r"\vdots ",
    "⋱": r"\ddots ",
    "≜": r"\triangleq ",
    "≝": r"\overset{\mathrm{def}}{=} ",
    "⟨": r"\langle ",
    "⟩": r"\rangle ",
    "⌈": r"\lceil ",
    "⌉": r"\rceil ",
    "⌊": r"\lfloor ",
    "⌋": r"\rfloor ",
}


def token(text):
    return "".join(SYMBOLS.get(c, c) for c in text)


def mathml(node):
    """A deliberately bounded presentation converter; unsupported structure abstains."""
    kids = [c for c in node.children if isinstance(c, Element)]
    tag = node.tag
    if tag in ("annotation", "annotation-xml"):
        return ""
    if tag == "semantics":
        return mathml(kids[0]) if kids else ""
    if tag == "mrow" and len(kids) >= 2 and kids[0].tag == kids[-1].tag == "mo":
        left, right = plain(kids[0]).strip(), plain(kids[-1]).strip()
        pairs = {"(": ")", "[": "]", "{": "}", "|": "|", "∥": "∥", "‖": "‖", "⟨": "⟩", "⌈": "⌉", "⌊": "⌋"}
        if pairs.get(left) == right and all(
            c.attrs.get("stretchy") != "false" and c.attrs.get("fence") != "false"
            for c in (kids[0], kids[-1])
        ):
            return (
                r"\left"
                + token(left)
                + " "
                + " ".join(mathml(c) for c in kids[1:-1])
                + r"\right"
                + token(right)
            )
    if tag in ("math", "mrow", "mstyle", "mpadded"):
        return " ".join(mathml(c) for c in kids)
    if tag in ("mi", "mn", "mo", "mtext"):
        text = plain(node).strip()
        if tag == "mtext":
            return r"\text{" + escape_text(text) + "}" if text else ""
        if tag == "mi":
            normalized = unicodedata.normalize("NFKD", text)
            font = node.attrs.get("class", "") + " " + node.attrs.get("mathvariant", "")
            if "mathcal" in font or (text and all("SCRIPT" in unicodedata.name(c, "") for c in text)):
                return r"\mathcal{" + token(normalized) + "}"
            if "mathbb" in font or "double-struck" in font:
                return r"\mathbb{" + token(normalized) + "}"
            if "bold" in font:
                return r"\boldsymbol{" + token(text) + "}"
            if text in {
                "log",
                "exp",
                "sin",
                "cos",
                "tan",
                "cot",
                "sinh",
                "cosh",
                "tanh",
                "arcsin",
                "arccos",
                "arctan",
                "det",
                "dim",
                "lim",
                "inf",
                "sup",
                "max",
                "min",
                "ker",
                "Pr",
                "poly",
                "Enc",
                "span",
                "Var",
                "sgn",
            }:
                return r"\operatorname{" + text + "}"
            if node.attrs.get("mathvariant") == "normal" and text.isascii() and text.isalpha():
                return r"\mathrm{" + text + "}"
            if len(text) > 1 and text.isascii() and text.isalpha():
                return (
                    r"\mathit{" + text + "}"
                    if node.attrs.get("mathvariant") == "italic"
                    else r"\mathrm{" + text + "}"
                )
        # Group multi-character identifiers so scripts bind to the whole token.
        return "{" + token(text) + "}" if tag == "mi" and len(text) > 1 else token(text)
    if tag == "mfrac" and len(kids) == 2:
        zero = bool(re.fullmatch(r"0(?:\.0+)?(?:pt|px|em|ex|%)?", node.attrs.get("linethickness", "")))
        return (
            (r"\genfrac{}{}{0pt}{}" if zero else r"\frac")
            + "{"
            + mathml(kids[0])
            + "}{"
            + mathml(kids[1])
            + "}"
        )
    if tag == "msqrt":
        return r"\sqrt{" + " ".join(mathml(c) for c in kids) + "}"
    if tag == "mroot" and len(kids) == 2:
        return r"\sqrt[" + mathml(kids[1]) + "]{" + mathml(kids[0]) + "}"
    if tag in ("msub", "msup", "msubsup", "munder", "mover", "munderover"):
        if len(kids) not in (2, 3):
            raise ValueError("Incomplete MathML script")
        base = mathml(kids[0])
        a = mathml(kids[1])
        b = mathml(kids[2]) if len(kids) == 3 else ""
        if tag == "mover":
            mark = plain(kids[1]).strip()
            accent = {
                "¯": r"\overline",
                "‾": r"\overline",
                "―": r"\overline",
                "→": r"\overrightarrow",
                "^": r"\widehat",
                "ˆ": r"\widehat",
                "~": r"\widetilde",
                "˜": r"\widetilde",
                "˙": r"\dot",
                "¨": r"\ddot",
            }.get(mark)
            return accent + "{" + base + "}" if accent else r"\overset{" + a + "}{" + base + "}"
        if tag == "munder":
            return r"\underset{" + a + "}{" + base + "}"
        if tag == "munderover":
            return "{" + base + "}_{" + a + "}^{" + b + "}"
        if tag == "msub":
            return "{" + base + "}_{" + a + "}"
        if tag == "msup":
            return "{" + base + "}^{" + a + "}"
        return "{" + base + "}_{" + a + "}^{" + b + "}"
    if tag == "mtable":
        return r"\begin{matrix}" + r"\\".join(mathml(c) for c in kids) + r"\end{matrix}"
    if tag in ("mtr", "mlabeledtr"):
        return "&".join(mathml(c) for c in kids)
    if tag == "mtd":
        return " ".join(mathml(c) for c in kids)
    if tag == "mphantom":
        return r"\phantom{" + " ".join(mathml(c) for c in kids) + "}"
    if tag == "mspace":
        return r"\, "
    if tag == "none":
        return ""
    # Multiscripts and enclosing notation require separate checked handling.
    raise ValueError("Unsupported MathML element: " + tag)


LABEL = re.compile(
    r"\b(Theorem|Lemma|Proposition|Corollary|Definition|Assumption|Conjecture)\s+([\dA-Z]+(?:\.[\dA-Z]+)*)\b"
)


def parse_source(html, arxiv_id):
    tree = Tree()
    tree.feed(html)
    if not re.search(r"\barXiv:\s*" + re.escape(arxiv_id) + r"\b", plain(tree.root)):
        raise ValueError("Source HTML does not declare the exact PDF arXiv version")
    units = []
    math_records = []
    issues = []

    def render(node, records):
        if isinstance(node, str):
            return re.sub(r"\s+", " ", node)
        if node.tag in ("script", "style", "annotation", "annotation-xml", "nav", "figure"):
            return ""
        if node.tag == "math":
            source = node.attrs.get("alttext", "")
            try:
                latex = mathml(node)
                error = None
                if not latex.strip() and source.strip():
                    raise ValueError("No supported presentation MathML")
            except ValueError as exc:
                latex = source
                error = str(exc)
            records.append(
                {"id": node.attrs.get("id", ""), "source_tex": source, "latex": latex, "error": error}
            )
            display = node.attrs.get("display") == "block"
            delimiter = "$$" if display else "$"
            return ("\n\n" if display else "") + delimiter + latex + delimiter + ("\n\n" if display else "")
        body = "".join(render(c, records) for c in node.children)
        if node.tag in ("p", "div", "table", "h6", "li"):
            body += "\n\n"
        return body

    previous = None
    for element in descendants(tree.root):
        if element.has("ltx_theorem"):
            title = next((n for n in descendants(element) if n.has("ltx_title_theorem")), None)
            match = LABEL.search(plain(title)) if title else None
            if not match:
                continue
            role, label = match[1].lower(), match[2]
            if role not in (
                "theorem",
                "lemma",
                "proposition",
                "corollary",
                "definition",
                "assumption",
                "conjecture",
            ):
                continue
            records = []
            body = render(element, records).strip()
            unit = {
                "key": f"{role}:{label}",
                "role": role,
                "label": label,
                "id": element.attrs.get("id", ""),
                "statement": body,
                "prose": plain(element),
                "math": records,
            }
            units.append(unit)
            math_records.extend(records)
            previous = unit
        elif element.has("ltx_proof"):
            title = next((n for n in descendants(element) if n.has("ltx_title_proof")), None)
            goal = LABEL.search(plain(title)) if title else None
            key = f"{goal[1].lower()}:{goal[2]}" if goal else previous["key"] if previous else None
            if not key:
                continue
            records = []
            body = render(element, records).strip()
            units.append(
                {
                    "key": "proof:" + key,
                    "role": "proof",
                    "label": key,
                    "id": element.attrs.get("id", ""),
                    "statement": body,
                    "prose": plain(element),
                    "math": records,
                }
            )
            math_records.extend(records)
    for unit in units:
        if any(m["error"] for m in unit["math"]):
            issues.append({"key": unit["key"], "reason": "unsupported_mathml"})
        elif len(unit["statement"]) > 12000:
            issues.append({"key": unit["key"], "reason": "statement_too_long"})
    return {
        "version": VERSION,
        "arxiv_id": arxiv_id,
        "units": units,
        "issues": issues,
        "math_count": len(math_records),
        "unit_count": len(units),
    }
