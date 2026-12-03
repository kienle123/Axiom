"""Fast, local text-layer parser. Anchors use displayed PDF page coordinates."""

import hashlib
import re

from .pdf_worker import run_parse_pdf
from .store import uid

PARSER_VERSION = "pymupdf-layout-v2"

_MATH_SHORT_BLOCK = re.compile(
    r"[=≤≥<>±∑∏∫√∞≈≠∈∉⊂⊆→↦^]|\\[A-Za-z]+|\(\d+(?:\.\d+)*\)|\b(?:exp|log|sin|cos|min|max|inf|sup)\b"
)
_PAGE_NUMBER = re.compile(r"\d{1,4}")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_keepable_text(text: str) -> bool:
    if len(text) >= 12:
        return True
    if len(text) < 3 or _PAGE_NUMBER.fullmatch(text):
        return False
    return bool(_MATH_SHORT_BLOCK.search(text))


def _detect_column_gutter(narrow_blocks: list[tuple], page_width: float) -> float | None:
    if page_width <= 0 or len(narrow_blocks) < 4:
        return None
    low, high = 0.40 * page_width, 0.60 * page_width
    candidates = [0.50 * page_width, 0.45 * page_width, 0.55 * page_width]
    xs_right = sorted({float(b[2]) for b in narrow_blocks})
    xs_left = sorted({float(b[0]) for b in narrow_blocks})
    for xr in xs_right:
        for xl in xs_left:
            if xl >= xr:
                mid = 0.5 * (xr + xl)
                if low <= mid <= high:
                    candidates.append(mid)

    best_gutter = None
    best_score = None
    for g in candidates:
        left = [b for b in narrow_blocks if b[2] <= g + 12.0]
        right = [b for b in narrow_blocks if b[0] >= g - 12.0]
        if len(left) < 2 or len(right) < 2:
            continue
        crossing = sum(1 for b in narrow_blocks if b[0] < g - 12.0 and b[2] > g + 12.0)
        if crossing > 1 or crossing >= 0.15 * len(narrow_blocks):
            continue
        score = (crossing, abs(g - 0.50 * page_width))
        if best_score is None or score < best_score:
            best_score = score
            best_gutter = g
    return best_gutter


def _order_page_blocks(blocks: list[tuple], page_width: float) -> list[tuple]:
    text_blocks = [b for b in blocks if len(b) <= 6 or b[6] == 0]
    if not text_blocks:
        return []
    narrow = [b for b in text_blocks if (b[2] - b[0]) <= 0.52 * page_width]
    gutter = _detect_column_gutter(narrow, page_width)
    if gutter is None:
        return sorted(text_blocks, key=lambda b: (round(b[1], 1), b[0]))

    spanning = sorted(
        (
            b
            for b in text_blocks
            if (b[2] - b[0]) >= 0.58 * page_width or (b[0] < gutter - 8.0 and b[2] > gutter + 8.0)
        ),
        key=lambda b: (b[1], b[0]),
    )
    non_spanning = [b for b in text_blocks if b not in spanning]

    bands: list[list[tuple]] = [[] for _ in range(len(spanning) + 1)]
    for b in non_spanning:
        cy = 0.5 * (b[1] + b[3])
        band_idx = len(spanning)
        for i, span in enumerate(spanning):
            if cy < span[1]:
                band_idx = i
                break
        bands[band_idx].append(b)

    ordered: list[tuple] = []
    for i, band in enumerate(bands):
        left = sorted((b for b in band if 0.5 * (b[0] + b[2]) <= gutter), key=lambda b: (b[1], b[0]))
        right = sorted((b for b in band if 0.5 * (b[0] + b[2]) > gutter), key=lambda b: (b[1], b[0]))
        ordered.extend(left)
        ordered.extend(right)
        if i < len(spanning):
            ordered.append(spanning[i])
    return ordered


def parse_pdf(content: bytes, filename: str):
    """Validate header and extract PDF text passages inside an isolated worker subprocess."""
    if not content.startswith(b"%PDF-"):
        raise ValueError("This file is not a PDF")
    return run_parse_pdf(content, filename)


def _parse_pdf_in_process(content: bytes, filename: str):
    import pymupdf

    if not content.startswith(b"%PDF-"):
        raise ValueError("This file is not a PDF")
    try:
        pdf = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise ValueError("The PDF could not be opened") from exc
    with pdf:
        if pdf.needs_pass:
            raise ValueError("Encrypted PDFs need to be unlocked before importing")
        if len(pdf) > 300:
            raise ValueError("The prototype supports PDFs with at most 300 pages")
        passages, page_sizes, empty = [], [], []
        for page_no, page in enumerate(pdf, 1):
            page_sizes.append([page.rect.width, page.rect.height])
            blocks = _order_page_blocks(page.get_text("blocks", sort=False), page.rect.width)
            count = 0
            for block in blocks:
                raw = block[4].strip()
                text = normalize(raw)
                if not _is_keepable_text(text):
                    continue
                display_rect = pymupdf.Rect(block[:4]) * page.rotation_matrix
                passages.append(
                    {
                        "id": uid(),
                        "page": page_no,
                        "bbox": list(display_rect),
                        "raw_bbox": list(block[:4]),
                        "text": text,
                        "raw_text": raw,
                    }
                )
                count += 1
            if not count:
                empty.append(page_no)
        warnings = [
            "Text-layer parsing only. Reading order, equations, tables, and symbols require visual inspection; no OCR or equation recognition is performed."
        ]
        if empty:
            warnings.append(
                f"No usable text on pages {', '.join(map(str, empty))}. OCR is not available in this prototype."
            )
        if not passages:
            raise ValueError("No selectable text found. This may be a scanned PDF; run OCR before importing.")
        metadata = dict(pdf.metadata or {})
        title = normalize(metadata.get("title") or "")
        if not title or title.lower() in {"untitled", "none"} or len(title) > 350:
            first = [p["text"] for p in passages if p["page"] == 1]
            title = next(
                (p for p in first if 25 < len(p) < 350 and not p.lower().startswith("arxiv:")),
                filename.rsplit(".", 1)[0],
            )
            # Adjacent title lines often arrive as separate text blocks. Use typography,
            # never a model inference, for this best-effort metadata fallback.
            top_lines = [
                line
                for b in pdf[0].get_text("dict")["blocks"]
                if "lines" in b
                for line in b["lines"]
                if line["bbox"][1] < pdf[0].mediabox.height * 0.20 and abs(line["dir"][0] - 1) < 0.01
            ]
            max_size = max((s["size"] for line in top_lines for s in line["spans"]), default=0)
            title_lines = [
                "".join(s["text"] for s in line["spans"] if s["size"] >= max_size - 0.2) for line in top_lines
            ]
            inferred = normalize(" ".join(t for t in title_lines if len(t.strip()) > 8))
            if 25 < len(inferred) < 350:
                title = inferred
            metadata["title_inferred"] = True
        metadata.update(
            {
                "parser": PARSER_VERSION,
                "parser_library": pymupdf.VersionBind,
                "page_sizes": page_sizes,
                "raw_blocks": passages,
                "anchor_coordinates": "displayed-page-top-left-points",
            }
        )
        return {
            "sha256": hashlib.sha256(content).hexdigest(),
            "title": title,
            "authors": normalize(metadata.get("author") or "Unknown"),
            "pages": len(pdf),
            "metadata": metadata,
            "warnings": warnings,
            "passages": passages,
        }
