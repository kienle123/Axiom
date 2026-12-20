---
id: POL-PROVENANCE
label: "POL · Immutable Verbatim Quotes & No Automatic Scientific Verification"
kind: policy
status: done
agent: "harness"
date: "2026-11-27"
enforced_by: code
applies_when: "Any change to PDF ingestion, extraction, proposal review, node editing, or RAG synthesis."
governs:
  - M0
  - M2
  - W-01
  - W-03
  - W-08
  - W-09
files:
  - backend/core/models.py
  - backend/extraction/providers.py
  - backend/sources/math_html.py
  - PROJECT/ISSUES.md
---
Stored `passages` and `Anchor.quote` values must remain verbatim substrings of the source document (`validate_provenance`). All extracted nodes remain `candidate: true` (`review_status: pending`) with `evaluations.scientific_validity = "unknown"`; automated heuristics or LLMs never mark scientific assertions as verified.
