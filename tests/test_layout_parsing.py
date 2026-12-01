"""Tests for layout-aware two-column ordering and short equation preservation."""

import pymupdf

from backend.core.parsing import PARSER_VERSION, parse_pdf


def test_two_column_layout_preserves_column_reading_order():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=612, height=792)
        # Spanning title across top of page.
        page.insert_textbox(
            pymupdf.Rect(50, 40, 560, 80),
            "Two-Column Quantum Transport Benchmarks and Scaling Bounds",
            fontsize=14,
        )
        # Left column blocks.
        page.insert_textbox(
            pymupdf.Rect(50, 120, 280, 180),
            "Left top paragraph introduces the spectral gap setup in detail.",
            fontsize=11,
        )
        page.insert_textbox(
            pymupdf.Rect(50, 240, 280, 300),
            "Left bottom lemma states the primary coercivity inequality.",
            fontsize=11,
        )
        # Right column blocks positioned at identical vertical coordinates.
        page.insert_textbox(
            pymupdf.Rect(330, 120, 560, 180),
            "Right top paragraph continues the proof from the left column.",
            fontsize=11,
        )
        page.insert_textbox(
            pymupdf.Rect(330, 240, 560, 300),
            "Right bottom conclusion summarizes the asymptotic convergence rate.",
            fontsize=11,
        )
        # Spanning footer across bottom of page.
        page.insert_textbox(
            pymupdf.Rect(50, 680, 560, 740),
            "Footer acknowledgment spanning full width across both columns of the entire benchmark manuscript.",
            fontsize=11,
        )
        content = pdf.tobytes()

    parsed = parse_pdf(content, "two-column.pdf")
    assert parsed["metadata"]["parser"] == PARSER_VERSION
    texts = [p["text"] for p in parsed["passages"]]
    assert texts[0].startswith("Two-Column")
    assert texts[1].startswith("Left top")
    assert texts[2].startswith("Left bottom")
    assert texts[3].startswith("Right top")
    assert texts[4].startswith("Right bottom")
    assert texts[5].startswith("Footer acknowledgment")


def test_short_math_blocks_preserved_and_page_numbers_skipped():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=612, height=792)
        page.insert_text((60, 80), "Theorem 1. Consider a bounded discrete walk on a lattice.")
        page.insert_text((60, 140), "x >= 0")
        page.insert_text((60, 200), "exp(-cn)")
        page.insert_text((60, 260), "(2.1)")
        page.insert_text((60, 320), "ab")
        page.insert_text((300, 760), "14")
        content = pdf.tobytes()

    parsed = parse_pdf(content, "short-math.pdf")
    texts = [p["text"] for p in parsed["passages"]]
    assert "x >= 0" in texts
    assert "exp(-cn)" in texts
    assert "(2.1)" in texts
    assert "ab" not in texts
    assert "14" not in texts
