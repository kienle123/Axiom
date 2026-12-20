---
id: POL-NEG-CONTROLS
label: "POL · Strict Negative Controls & No Retrieval-Created Graph Edges"
kind: policy
status: done
agent: "harness"
date: "2026-11-27"
enforced_by: code
applies_when: "Any change to offline extraction, discourse cues, or scattered-support retrieval."
governs:
  - M2
  - W-08
files:
  - backend/extraction/pipeline/__init__.py
  - backend/retrieval/semantic_retrieval.py
  - tests/test_cpu_pipeline.py
  - PROJECT/ISSUES.md
---
Comparison/analogy phrasing, negated statements, future-work proposals, contextual mentions, reverse proof-goal mentions, and external bracketed citations must never create `requires` or `derived_from` edges. Scattered-support retrieval only surfaces candidate bundles for human review.
