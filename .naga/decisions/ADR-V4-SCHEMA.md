---
id: ADR-V4-SCHEMA
label: "ADR-V4-SCHEMA · Coordinated SQLite v4 migration & 1280x720 pane budget"
kind: decision
status: done
agent: "User (project owner)"
date: "2026-12-16"
governs:
  - W-00
  - W-02
  - W-03
  - W-05
  - W-08
files:
  - PROJECT/MILESTONES.md
  - docs/SCIENTIFIC_READING_UX_SPEC.md
  - docs/VISUALIZATION_SPEC.md
  - backend/core/store.py
---
## Rationale
Both Scientific Reading UX (`M1`, `M2`, `R1`, anchor metadata, premise grouping) and Quantitative Visualization (`node_visualizations`, `visualizations/` disk storage) extend SQLite and backups. Landing them in one coordinated `DATABASE_VERSION = 4` bump avoids stacked migrations while `W-00` locked the `1280x720` two-pane budget and `W-01` -> `W-02` sequencing.

## Alternatives
- Land separate SQLite v4 and v5 migrations for UX and Visualization tracks independently.
