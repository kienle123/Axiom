"""Fast, local text-layer parser. Anchors use displayed PDF page coordinates."""

import hashlib
import re

import pymupdf

from .store import uid

PARSER_VERSION = "pymupdf-blocks-v1"


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_pdf(content: bytes, filename: str):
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
            blocks = page.get_text("blocks", sort=True)
            count = 0
            for block in blocks:
                if len(block) > 6 and block[6] != 0:
                    continue
                raw = block[4].strip()
                text = normalize(raw)
                if len(text) < 12:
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
