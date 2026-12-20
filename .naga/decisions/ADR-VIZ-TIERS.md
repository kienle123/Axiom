---
id: ADR-VIZ-TIERS
label: "ADR-VIZ-TIERS · Tiered Quantitative Visualization (Option A previews + safe AST)"
kind: decision
status: done
agent: "User (project owner)"
date: "2026-12-09"
governs:
  - W-05
  - W-06
  - W-07
  - W-11
files:
  - docs/VISUALIZATION_SPEC.md
  - frontend/src/plotExpression.ts
  - frontend/src/NodeVisualization.tsx
---
## Rationale
Use declarative Tier 0/1 specs evaluated by a shared deterministic math AST engine (`math_eval.py` + `plotExpression.ts` v2, zero `eval`) with ephemeral in-memory previews (`Option A`) and explicit **Save to node** persistence, deferring opt-in sandboxed Tier 2 HTML applets (`W-11`) until after Increment 1C.

## Alternatives
- Allow arbitrary agent-generated HTML/JS visualizations by default without declarative Tier 0/1 bounds.
