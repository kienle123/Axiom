---
id: EVD-W03-READING-UX
label: "EVD · W-03 Resume M1, Memory Cards M2 & 3-Axis Review R1 Verification"
kind: evidence
status: done
agent: "verifier"
date: "2026-12-19"
verified_by_targets:
  - W-03
files:
  - backend/api/reading.py
  - backend/workspace/graph_editing.py
  - frontend/src/readingMemory.ts
  - frontend/src/components/PaperBrief.tsx
  - frontend/src/Inspector.tsx
  - frontend/src/App.tsx
  - tests/test_reading_ux.py
  - frontend/src/__tests__/ReadingMemory.test.ts
  - PROJECT/MILESTONES.md
verification:
  command: "npm run lint && npm run build && npm run test:ui && npm run test:frontend && .venv/bin/python -m pytest -q tests/test_reading_ux.py tests/test_v4_migration.py tests/test_backups.py tests/test_openapi_sync.py tests/test_workspace.py tests/test_graph_editing.py && npm run security:check"
  exitCode: 0
  passed: true
  summary: "Ruff check/format (105 files) + ESLint/Prettier (0 errors) + Vite build (2.03s) + Vitest 10 files (28/28) + Node tests (47/47) + pytest (60/60) + security:check (73 lockfile hashes, Ruff S-rules, 23/23 security tests)"
  verdict: "PASS"
  timestamp: "2026-12-19T20:49:28Z"
---
Verified `W-03` (`M1` SQLite resume state with overwrite guard & removed-node fallback, `M2` 6-prompt memory cards + per-node takeaways + `30s`/`2m`/`5m` timed recaps, and `R1` independent 3-axis review without bumping `nodes.version`).
