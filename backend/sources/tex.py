"""Import versioned arXiv TeX and resolve explicit, PDF-backed references."""

import gzip
import hashlib
import io
import json
import re
import tarfile
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import PurePosixPath

import httpx

from ..core.models import Anchor, ExtractedEdge, Extraction
from ..core.store import dump
from ..extraction.indices import search_normalize
from .math_html import ARXIV, atomic, detect_id, source_dir

VERSION = "tex-references-v4"
MAX_DOWNLOAD = 25 * 1024 * 1024
MAX_UNPACKED = 64 * 1024 * 1024
MAX_TEX = 4 * 1024 * 1024
RESULT_TYPES = {
    "theorem": "theorem",
    "lemma": "lemma",
    "proposition": "proposition",
    "corollary": "corollary",
    "definition": "concept",
    "assumption": "assumption",
    "conjecture": "hypothesis",
    "equation": "mathematical_relation",
}
REASONING_TYPES = {"proof", "derivation", *RESULT_TYPES.values()}
COMMAND_START = r"(?<!\\)\\"
INCLUDE = re.compile(COMMAND_START + r"(?:input|include)\s*\{([\w./-]+)\}")
ENV = re.compile(COMMAND_START + r"(begin|end|label)\s*\{([^{}\s]{1,160})\}")
REF = re.compile(COMMAND_START + r"(?:ref|cref|Cref|autoref|eqref)\*?\s*\{([\w:./,-]{1,240})\}")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\\])|\n\s*\n")
MATH_SPAN = re.compile(r"\$\$.*?\$\$|(?<!\\)\$[^$]*\$|\\\(.*?\\\)|\\\[.*?\\\]", re.S)
MATH_GAP = "axiomformulagap"
CUE = re.compile(
    r"^(?:by|from|using|utilizing|applying|invoking|we (?:use|apply|invoke|showed in))"
    r"(?: the (?:bound|result|conclusion|conditions) (?:of|in|from))?"
    r"(?: (?:the )?(?:theorem|lemma|proposition|corollary|definition|assumption|conjecture|equation))?$",
    re.I,
)
STRUCTURAL_CUE = re.compile(
    r"\b(?:by|from|using|utilizing|applying|invoking|via|implies?|shows?|gives?|establishes?|guarantees?|states?|asserts?|provides?|thanks\s+to|make\s+use\s+of|as\s+in|hypotheses\s+of|assumptions\s+of|conditions\s+(?:of|in)|eqref)\b",
    re.I,
)
EXCLUDE = re.compile(
    r"\b(?:not|never|without|compare|analogy|analogous|similar|"
    r"see also|if|may|might|could|would|future work|future experiment|propose to|plan to|intend to)\b",
    re.I,
)


def _split_ref_keys(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def _files(content):
    """Read bounded ordinary files in memory. Never extract archive paths."""
    if content.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(content)) as stream:
            content = stream.read(MAX_UNPACKED + 1)
        if len(content) > MAX_UNPACKED:
            raise ValueError("Unpacked TeX archive exceeds 64 MiB")
    if content.startswith((b"%PDF-", b"<")):
        raise ValueError("arXiv returned a PDF or web page instead of TeX")
    try:
        archive = tarfile.open(fileobj=io.BytesIO(content), mode="r:")
    except tarfile.ReadError:
        if len(content) > MAX_TEX:
            raise ValueError("TeX text exceeds 4 MiB")
        return {"main.tex": content.decode("utf-8-sig", errors="replace")}
    with archive:
        files = {}
        size = 0
        for i, entry in enumerate(archive):
            if i >= 2048:
                raise ValueError("TeX archive has too many entries")
            path = PurePosixPath(entry.name)
            if not entry.isfile() or path.is_absolute() or ".." in path.parts or "\\" in entry.name:
                continue
            if path.suffix.lower() not in ("", ".tex") or path.name.startswith("."):
                continue
            size += entry.size
            if size > MAX_TEX or path.as_posix() in files:
                raise ValueError("TeX archive has oversized or ambiguous source files")
            with closing(archive.extractfile(entry)) as stream:
                files[path.as_posix()] = stream.read().decode("utf-8-sig", errors="replace")
        return files


def _visible_tex(text):
    text = re.sub(r"(?<!\\)%[^\n]*", "", text)
    text = re.sub(r"\\verb\*?([^\w\s]).*?\1", " ", text)
    text = re.sub(r"\\begin\{(verbatim\*?|comment|lstlisting|minted)\}.*?\\end\{\1\}", " ", text, flags=re.S)
    return re.sub(r"\\iffalse\b(?:[^\\]|\\(?!if|fi\b))*\\fi\b", " ", text)


def _document(content):
    files = {name: _visible_tex(value) for name, value in _files(content).items()}
    roots = [name for name, value in files.items() if r"\begin{document}" in value]
    if len(roots) != 1:
        raise ValueError("Could not identify a unique TeX main document")
    root = roots[0]
    used = 0

    def expand(name, stack):
        nonlocal used
        if name in stack or len(stack) >= 24:
            raise ValueError("TeX files contain circular or deeply nested includes")
        text = files[name]
        used += len(text)
        if used > MAX_TEX:
            raise ValueError("Combined TeX text exceeds 4 MiB")

        def include(match):
            ref = PurePosixPath(match[1])
            if ref.is_absolute() or ".." in ref.parts:
                return "\n\n"
            names = [PurePosixPath(root).parent / ref, PurePosixPath(name).parent / ref, ref]
            paths = {
                path
                for candidate in names
                for path in (candidate.as_posix(), candidate.as_posix() + ".tex")
                if path in files
            }
            if len(paths) > 1:
                raise ValueError("Ambiguous TeX include path in the source archive")
            return "\n" + expand(paths.pop(), (*stack, name)) + "\n" if paths else "\n\n"

        return INCLUDE.sub(include, text)

    return expand(root, ())


def _prose(text):
    text = MATH_SPAN.sub(" ", text)
    text = re.sub(r"\\(?:label|cite\w*|ref|cref|Cref|autoref|eqref)\*?\s*\{[^{}]*\}", " ", text)
    return re.sub(r"\\[A-Za-z]+\*?|[{}~]", " ", text)


def _tokens(text):
    return tuple(re.findall(r"[\w]+", text.casefold()))


def _context(sentence, ref):
    """A single explicit use, with enough text after the reference to align."""
    keys = _split_ref_keys(ref[1])
    if len(list(REF.finditer(sentence))) != 1 or len(keys) != 1 or EXCLUDE.search(_prose(sentence)):
        return None
    cue = " ".join(_tokens(_prose(sentence[: ref.start()])))
    suffix = _tokens(_prose(MATH_SPAN.sub(" " + MATH_GAP + " ", sentence[ref.end() :])))
    words = [word for word in suffix if word != MATH_GAP]
    if (
        not CUE.fullmatch(cue)
        or len(words) < 5
        or len(suffix) > 160
        or suffix.count(MATH_GAP) > 2
        or sum(len(w) >= 4 for w in words) < 3
    ):
        return None
    return cue, suffix


def _reference_aliases(preamble, body):
    """Expand only literal one-argument wrappers around a single local reference."""
    definitions = re.findall(
        r"\\(?:newcommand|renewcommand|DeclareRobustCommand)\*?\s*\{\\([A-Za-z]+)\}",
        preamble,
    )
    counts = Counter(definitions)
    wrappers = re.finditer(
        r"\\newcommand\s*\{\\([A-Za-z]+)\}\s*\[1\]\s*\{\s*"
        r"(?:\\hyperref\[([\w:./-]*#1[\w:./-]*)\]\{\s*)?"
        r"([A-Za-z]+)[\s~]+\\ref\*?\{([\w:./-]*#1[\w:./-]*)\}"
        r"\s*(\}?)\s*\}",
        preamble,
    )
    aliases = {}
    for wrapper in wrappers:
        command, destination, title, label, inner_close = wrapper.groups()
        if (
            counts[command] == 1
            and title.lower() in RESULT_TYPES
            and ((not destination and not inner_close) or (destination == label and inner_close))
        ):
            aliases[command] = (title, label)
    if not aliases:
        return body
    pattern = re.compile(COMMAND_START + r"(" + "|".join(aliases) + r")\s*\{([\w:./-]{1,150})\}")

    def replace(match):
        title, label = aliases[match[1]]
        return title + r"~\ref{" + label.replace("#1", match[2]) + "}"

    expanded = pattern.sub(replace, body)
    if len(expanded) > MAX_TEX:
        raise ValueError("Expanded reference text exceeds 4 MiB")
    return expanded


def parse_tex(content):
    text = _document(content)
    preamble, _, body = text.partition(r"\begin{document}")
    body, end, _ = body.partition(r"\end{document}")
    if not end:
        raise ValueError("TeX document has no end marker")
    body = _reference_aliases(preamble, body)
    roles = {**RESULT_TYPES, "proof": "proof", "derivation": "derivation"}
    for name, title in re.findall(r"\\newtheorem\*?\s*\{(\w+)\}\s*(?:\[[^\]]+\]\s*)?\{(\w+)\}", preamble):
        if title.lower() in RESULT_TYPES:
            roles[name] = RESULT_TYPES[title.lower()]
    labels = defaultdict(list)
    uses = []
    header_links = []
    proofs = []
    result_premises = defaultdict(list)
    stack = []
    prev_result_keys: list[str] = []
    prev_result_end = -1
    for token in ENV.finditer(body):
        command, name = token.groups()
        if command == "begin":
            if len(stack) >= 128:
                raise ValueError("TeX environments are nested too deeply")
            stack.append((name, token.start(), token.end(), [], []))
        elif command == "label" and stack:
            stack[-1][3].append(name)
        elif command == "label":
            labels[name].append(None)
        elif stack and stack[-1][0] == name:
            _, begin, start, keys, children = stack.pop()
            if stack:
                stack[-1][4].append((begin, token.end()))
            role = roles.get(name)
            if role not in REASONING_TYPES:
                for key in keys:
                    labels[key].append(None)
                continue
            block = body[start : token.start()]
            for left, right in reversed(children):
                block = block[: left - start] + "\n\n" + block[right - start :]
            simple = not re.search(r"\\(?:begin|if\w*|else|fi)\b", block)
            title_match = re.match(r"^\s*\[([^\]]{2,220})\]", block)
            title = _prose(title_match[1]).strip() if title_match else ""
            raw_title = title_match[1] if title_match else ""
            for key in keys:
                entry = {"role": role, "text": _prose(block)[:5000]}
                if title:
                    entry["title"] = title
                labels[key].append(entry if simple and role in RESULT_TYPES.values() else None)
            if simple and role in RESULT_TYPES.values() and keys and raw_title and r"\cite" not in raw_title:
                title_guard = re.search(
                    r"\b(?:not|never|without|unlike|similar to|compare)\b", raw_title, re.I
                )
                has_informal = bool(re.search(r"\binformal\b", raw_title, re.I))
                if not title_guard and (not re.search(r"\bsee also\b", raw_title, re.I) or has_informal):
                    reverse_link = bool(
                        re.search(r"\bformal\s+(?:statement|version)\s+of\b", raw_title, re.I)
                    )
                    if (
                        reverse_link
                        or has_informal
                        or re.search(
                            r"\b(?:formalized|stated\s+formally|formally\s+stated|restated|proved|proven|established)\s+in\b",
                            raw_title,
                            re.I,
                        )
                        or re.match(r"^\s*(?:[A-Za-z]+[\s~]+)?\\(?:ref|cref|Cref|autoref)\*?\{", raw_title)
                    ):
                        for key in keys:
                            for rm in REF.finditer(raw_title):
                                for t_key in _split_ref_keys(rm[1]):
                                    if t_key not in keys:
                                        header_links.append(
                                            {
                                                "source_label": key,
                                                "target_label": t_key,
                                                "reverse": reverse_link,
                                            }
                                        )
            goal_labels: list[str] = []
            if role in ("proof", "derivation"):
                if raw_title:
                    for rm in REF.finditer(raw_title):
                        goal_labels.extend(_split_ref_keys(rm[1]))
                if (
                    not goal_labels
                    and prev_result_keys
                    and not re.sub(r"(?:\s|\\label\{[^{}]*\})+", "", body[prev_result_end:begin])
                ):
                    goal_labels = list(prev_result_keys)
            if simple and role in REASONING_TYPES:
                clean_block = re.sub(r"^\s*\[[^\]]*\]", "", block)
                clean_block = re.sub(r"^\s*\\label\{[^{}]*\}", "", clean_block)
                premise_keys: list[str] = []
                excluded_goals = set(goal_labels) | set(keys)
                for sentence in SENTENCE_END.split(clean_block):
                    ref = REF.search(sentence)
                    context = _context(sentence, ref) if ref else None
                    if context:
                        cue, suffix = context
                        uses.append({"role": role, "label": ref[1], "cue": cue, "suffix": suffix})
                    prose_sent = _prose(sentence)
                    if EXCLUDE.search(prose_sent) or re.search(r"\bfor example\b", prose_sent, re.I):
                        continue
                    sent_refs = list(REF.finditer(sentence))
                    if not sent_refs:
                        continue
                    if (
                        role in ("proof", "derivation")
                        or STRUCTURAL_CUE.search(prose_sent)
                        or re.search(r"\\eqref\*?\s*\{", sentence)
                    ):
                        for rm in sent_refs:
                            for p_key in _split_ref_keys(rm[1]):
                                if p_key not in excluded_goals and p_key not in premise_keys:
                                    premise_keys.append(p_key)
                if role in ("proof", "derivation"):
                    proofs.append(
                        {
                            "role": role,
                            "goal_labels": goal_labels,
                            "text": _prose(clean_block)[:5000],
                            "premise_labels": premise_keys,
                        }
                    )
                elif role in RESULT_TYPES.values() and premise_keys:
                    for key in keys:
                        result_premises[key].extend(k for k in premise_keys if k not in result_premises[key])
            if not stack and role in ("theorem", "lemma", "proposition", "corollary") and keys:
                prev_result_keys = list(keys)
                prev_result_end = token.end()
            elif not stack:
                prev_result_keys = []
            if len(labels) > 5000 or len(uses) > 5000:
                raise ValueError("TeX source has too many labels or references")
        elif command == "end":
            # A mismatched environment cannot safely establish ownership of a label.
            for _, _, _, keys, _ in stack:
                for key in keys:
                    labels[key].append(None)
            stack.clear()
    for _, _, _, keys, _ in stack:
        for key in keys:
            labels[key].append(None)
    targets = {key: matches[0] for key, matches in labels.items() if len(matches) == 1 and matches[0]}
    if not targets:
        raise ValueError("No supported labeled results were found in the TeX source")
    return {
        "targets": targets,
        "uses": uses,
        "header_links": header_links,
        "proofs": proofs,
        "result_premises": dict(result_premises),
    }


def download_tex(arxiv_id):
    if not ARXIV.fullmatch(arxiv_id):
        raise ValueError("An exact versioned arXiv ID is required")
    url = "https://arxiv.org/src/" + arxiv_id
    try:
        with httpx.Client(timeout=40, trust_env=False, follow_redirects=False) as client:
            with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                response.raise_for_status()
                data = bytearray()
                for part in response.iter_raw():
                    if len(data) + len(part) > MAX_DOWNLOAD:
                        raise ValueError("TeX download exceeds 25 MiB")
                    data.extend(part)
        return bytes(data)
    except httpx.HTTPError as exc:
        raise ValueError("Exact-version arXiv TeX could not be downloaded. Try again later.") from exc


def _pdf(store, document_id):
    with store.connect() as db:
        doc = db.execute("SELECT sha256 FROM documents WHERE id=?", (document_id,)).fetchone()
    if not doc:
        raise ValueError("Paper not found")
    path = store.root / "documents" / f"{document_id}.pdf"
    if hashlib.sha256(path.read_bytes()).hexdigest() != doc["sha256"]:
        raise ValueError("Stored PDF bytes changed")
    return path, doc["sha256"]


def _pointer(store, document_id):
    return source_dir(store, document_id) / "tex-current.json"


def import_tex(store, document_id):
    path, pdf_hash = _pdf(store, document_id)
    arxiv_id = detect_id(path)
    if not arxiv_id:
        raise ValueError("No unique versioned arXiv ID was found in this PDF")
    content = download_tex(arxiv_id)
    parsed = _parse_archive(content)
    digest = hashlib.sha256(content).hexdigest()
    pointer = _pointer(store, document_id)
    atomic(pointer.parent / (digest + ".tex-source"), content)
    atomic(pointer, dump({"sha256": digest, "pdf_sha256": pdf_hash, "arxiv_id": arxiv_id}).encode())
    return _summary(parsed, arxiv_id)


def _parse_archive(content):
    try:
        return parse_tex(content)
    except (OSError, EOFError, tarfile.TarError) as exc:
        raise ValueError("The arXiv TeX archive could not be read") from exc


def load_tex(store, document_id):
    pointer = _pointer(store, document_id)
    if not pointer.exists():
        return None
    try:
        meta = json.loads(pointer.read_text())
        digest = meta["sha256"]
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Invalid TeX source checksum")
        path, pdf_hash = _pdf(store, document_id)
        if pdf_hash != meta["pdf_sha256"] or detect_id(path) != meta["arxiv_id"]:
            raise ValueError("TeX source and PDF versions differ")
        source = pointer.parent / (digest + ".tex-source")
        if source.stat().st_size > MAX_DOWNLOAD:
            raise ValueError("TeX snapshot is too large")
        content = source.read_bytes()
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("TeX snapshot checksum differs")
        return {**_parse_archive(content), **meta}
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise ValueError("Saved TeX is unavailable or damaged. Download the source again.") from exc


def _summary(parsed, arxiv_id):
    return {"arxiv_id": arxiv_id, "labels": len(parsed["targets"]), "uses": len(parsed["uses"])}


def tex_status(store, document_id):
    try:
        source = load_tex(store, document_id)
        return {"source": _summary(source, source["arxiv_id"]) if source else None, "error": None}
    except ValueError as exc:
        return {"source": None, "error": str(exc)}


def _windows(tokens, size):
    return {tokens[i : i + size] for i in range(len(tokens) - size + 1)}


def _label_nodes(source, nodes):
    by_role = defaultdict(list)
    for node in nodes:
        text = " ".join(a.quote for a in node.anchors)
        by_role[node.type].append((node, _windows(_tokens(text), 5)))
    matched = {}
    generic_titles = {"informal", "main theorem", "main result", "formal statement", "restatement"}
    for label, target in source["targets"].items():
        tokens = _tokens(target["text"])
        # Optional theorem headings are omitted from the comparison.
        windows = _windows(tokens, 5)
        if windows:
            candidates = [
                node
                for node, pdf in by_role[target["role"]]
                if len(windows & pdf) >= min(3, len(windows))
                and len(windows & pdf) / min(len(windows), len(pdf)) >= 0.25
            ]
            if len(candidates) == 1:
                matched[label] = candidates[0]
                continue
        title = target.get("title") or ""
        norm_title = search_normalize(title)
        if len(norm_title) >= 6 and norm_title not in generic_titles:
            title_candidates = [
                node
                for node, _ in by_role[target["role"]]
                if norm_title in search_normalize((node.original_statement or node.statement)[:240])
            ]
            if len(title_candidates) == 1:
                matched[label] = title_candidates[0]
    counts = Counter(node.key for node in matched.values())
    return {label: node for label, node in matched.items() if counts[node.key] == 1}


def _anchor_candidates(nodes):
    by_cue = defaultdict(list)
    for node in nodes:
        if node.type not in REASONING_TYPES:
            continue
        for anchor in node.anchors:
            for sentence in SENTENCE_END.split(anchor.quote):
                quote = sentence.strip()
                if not quote or len(quote) > 1800 or EXCLUDE.search(quote):
                    continue
                words = _tokens(quote)
                for length in range(1, min(9, len(words))):
                    cue = " ".join(words[:length])
                    if CUE.fullmatch(cue):
                        by_cue[(node.type, cue)].append(
                            (node.key, Anchor(passage_id=anchor.passage_id, quote=quote), words[length:])
                        )
    return by_cue


def _suffix_pattern(suffix):
    tokens = " ".join(suffix)
    # A bounded wildcard covers an author's inline formula. All prose remains literal.
    return re.compile(re.escape(tokens).replace(re.escape(MATH_GAP), r"(?:\w{1,50}(?: \w{1,50}){0,39})"))


def _matches_suffix(pdf, pattern, expected_reference):
    # The evidence always comes from the PDF. A clear conflicting printed number
    # defeats the match, even when the words around it agree.
    for offset in range(5):
        reference = pdf[:offset]
        if any(not re.fullmatch(r"\d+\w?|[a-z]|[lIi]+", word) for word in reference):
            continue
        if reference and reference[0][0].isdigit() and expected_reference != reference:
            continue
        if pattern.fullmatch(" ".join(pdf[offset:])):
            return True
    return False


def _reaches(graph, start, goal):
    pending = [start]
    visited = set()
    while pending:
        node = pending.pop()
        if node == goal:
            return True
        if node not in visited:
            visited.add(node)
            pending.extend(graph[node])
    return False


def add_tex_edges(result, source):
    """Resolve TeX targets, proofs, header links, and PDF-anchored premise links."""
    targets = _label_nodes(source, result.nodes)
    quotes = _anchor_candidates(result.nodes)
    proposals = defaultdict(dict)
    skipped = Counter()
    for use in source["uses"]:
        target = targets.get(use["label"])
        if not target:
            skipped["unmatched target"] += 1
            continue
        header = re.match(
            r"^(?:Theorem|Lemma|Proposition|Corollary|Definition|Assumption|Conjecture|Equation)\s+"
            r"\(?([\da-z]+(?:\.[\da-z]+)*)\b",
            target.original_statement,
            re.I,
        )
        number = _tokens(header[1]) if header else None
        pattern = _suffix_pattern(use["suffix"])
        candidates = {
            (key, a.passage_id, a.quote): a
            for key, a, suffix in quotes[(use["role"], use["cue"])]
            if _matches_suffix(suffix, pattern, number)
        }
        if len(candidates) != 1:
            skipped["ambiguous or missing PDF quote"] += 1
            continue
        key, anchor = next(iter(candidates.items()))
        proposals[key][target.key] = (anchor, use["label"])

    reasoning = defaultdict(set)
    existing = defaultdict(list)
    existing_proved = defaultdict(set)
    by_key = {n.key: n for n in result.nodes}
    for edge in result.edges:
        if edge.type in ("requires", "derived_from", "proved_by"):
            reasoning[edge.source_key].add(edge.target_key)
            existing[edge.source_key].append(edge)
        if edge.type == "proved_by":
            existing_proved[edge.source_key].add(edge.target_key)

    edges = list(result.edges)
    added = []
    proofs_matched = 0
    header_links_added = 0

    def try_add_edge(source_key, target_key, rel_type, anchor, rationale, label=""):
        if source_key == target_key:
            return False
        if target_key in reasoning[source_key]:
            skipped["already found by PDF rules"] += 1
            return False
        if _reaches(reasoning, target_key, source_key):
            skipped["self reference or reasoning cycle"] += 1
            return False
        if len(edges) >= 600:
            skipped["relationship limit"] += 1
            return False
        edges.append(
            ExtractedEdge(
                source_key=source_key,
                target_key=target_key,
                type=rel_type,
                anchors=[anchor],
                rationale=rationale,
            )
        )
        reasoning[source_key].add(target_key)
        added.append({"source_key": source_key, "target_key": target_key, "label": label})
        return True

    for key, links in proposals.items():
        if len(links) != 1:
            skipped["conflicting reference matches"] += 1
            continue
        source_key, _, _ = key
        target_key, (anchor, label) = next(iter(links.items()))
        if any(
            anchor.passage_id == previous.passage_id
            and (anchor.quote in previous.quote or previous.quote in anchor.quote)
            for e in existing[source_key]
            for previous in e.anchors
        ):
            skipped["conflicts with PDF link"] += 1
            continue
        if try_add_edge(
            source_key,
            target_key,
            "requires",
            anchor,
            f"Explicit TeX reference to {label} in arXiv:{source['arxiv_id']}, "
            "matched to this PDF passage. Review the dependency before accepting.",
            label=label,
        ):
            pass

    # Match TeX proofs to PDF proof nodes via resolved goal_labels or 5-gram prose overlap.
    proof_windows = [
        (node, _windows(_tokens(" ".join(a.quote for a in node.anchors)), 5))
        for node in result.nodes
        if node.type.value in ("proof", "derivation") and node.anchors
    ]
    matched_proof_pairs = []
    for tp in source.get("proofs", ()):
        goal_proof_keys = {
            e.target_key
            for g_lbl in tp.get("goal_labels", ())
            if g_lbl in targets
            for e in edges
            if e.source_key == targets[g_lbl].key and e.type == "proved_by"
        }
        p_node = None
        if len(goal_proof_keys) == 1:
            p_node = by_key.get(next(iter(goal_proof_keys)))
        else:
            tw = _windows(_tokens(tp.get("text", "")), 5)
            if tw:
                p_cands = [
                    node
                    for node, pw in proof_windows
                    if pw and len(tw & pw) >= min(4, len(tw)) and len(tw & pw) / min(len(tw), len(pw)) >= 0.25
                ]
                if len(p_cands) == 1:
                    p_node = p_cands[0]
        if not p_node or not p_node.anchors:
            continue
        proofs_matched += 1
        matched_proof_pairs.append((p_node, tp.get("premise_labels", ())))
        for g_lbl in tp.get("goal_labels", ()):
            g_node = targets.get(g_lbl)
            if not g_node or p_node.key in existing_proved[g_node.key]:
                continue
            if try_add_edge(
                g_node.key,
                p_node.key,
                "proved_by",
                p_node.anchors[0],
                f"TeX proof header in arXiv:{source['arxiv_id']} establishes {g_lbl}.",
                label=g_lbl,
            ):
                existing_proved[g_node.key].add(p_node.key)

    for hl in source.get("header_links", ()):
        src_node = targets.get(hl["source_label"])
        tgt_node = targets.get(hl["target_label"])
        if not src_node or not tgt_node:
            continue
        s_node, t_node = (tgt_node, src_node) if hl.get("reverse") else (src_node, tgt_node)
        if s_node.anchors and try_add_edge(
            s_node.key,
            t_node.key,
            "derived_from",
            s_node.anchors[0],
            f"TeX result header in arXiv:{source['arxiv_id']} links to {hl['target_label']}.",
            label=hl["target_label"],
        ):
            header_links_added += 1

    for p_node, premise_labels in matched_proof_pairs:
        for p_lbl in premise_labels:
            tgt_node = targets.get(p_lbl)
            if not tgt_node:
                continue
            try_add_edge(
                p_node.key,
                tgt_node.key,
                "requires",
                p_node.anchors[0],
                f"Explicit TeX reference to {p_lbl} in arXiv:{source['arxiv_id']}. Review the dependency before accepting.",
                label=p_lbl,
            )

    for r_lbl, premise_labels in source.get("result_premises", {}).items():
        r_node = targets.get(r_lbl)
        if not r_node or not r_node.anchors:
            continue
        for p_lbl in premise_labels:
            tgt_node = targets.get(p_lbl)
            if not tgt_node:
                continue
            try_add_edge(
                r_node.key,
                tgt_node.key,
                "requires",
                r_node.anchors[0],
                f"Explicit TeX reference to {p_lbl} in arXiv:{source['arxiv_id']}. Review the dependency before accepting.",
                label=p_lbl,
            )

    report = {
        "version": VERSION,
        "arxiv_id": source["arxiv_id"],
        "source_sha256": source["sha256"],
        "references_considered": len(source["uses"]),
        "matched_labels": len(targets),
        "proofs_matched": proofs_matched,
        "header_links_added": header_links_added,
        "edges_added": len(added),
        "added": added,
        "skipped": dict(skipped),
    }
    updated = result.model_dump()
    updated["edges"] = edges
    return Extraction.model_validate(updated), report
