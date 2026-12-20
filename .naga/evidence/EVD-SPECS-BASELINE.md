---
id: EVD-SPECS-BASELINE
label: "EVD · Reading UX & Quantitative Visualization Specs Reconciled"
kind: evidence
status: done
agent: "@agent"
date: "2026-12-16"
verified_by_targets:
  - M8
  - W-00
files:
  - docs/SCIENTIFIC_READING_UX_SPEC.md
  - docs/VISUALIZATION_SPEC.md
  - PROJECT/MILESTONES.md
  - PROJECT/DECISIONS.md
verification:
  command: "Reconcile SCIENTIFIC_READING_UX_SPEC.md (v0.4) & VISUALIZATION_SPEC.md (v0.5) with DEC-002"
  exitCode: 0
  passed: true
  summary: "M8 specs reconciled and W-00 DEC-002 3-tab layout + 1280x720 pane budget locked in PROJECT/MILESTONES.md and PROJECT/DECISIONS.md"
  verdict: "PASS"
  timestamp: "2026-12-16T00:00:00Z"
---
Confirmed all cross-cutting dependencies, `DEC-002` layout lock (`Graph | Read | Review`), SQLite `v4` convergence (`W-02`), and `1280x720` pane-budget decisions (`W-00`) are captured in `PROJECT/MILESTONES.md` and `PROJECT/DECISIONS.md`.
