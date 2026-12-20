---
id: EVD-W02-V4-SCHEMA
label: "EVD · W-02 Unified SQLite v4 Migration, Models & Backup Verification"
kind: evidence
status: done
agent: "verifier"
date: "2026-12-19"
verified_by_targets:
  - W-02
files:
  - backend/core/store.py
  - backend/core/models.py
  - backend/workspace/visualization_files.py
  - backend/workspace/backups.py
  - backend/workspace/migration.py
  - scripts/ops/backup_workspace.py
  - tests/test_v4_migration.py
  - PROJECT/MILESTONES.md
verification:
  command: "npm run lint && npm run build && npm run test:ui && npm run test:frontend && .venv/bin/python -m pytest -q tests/test_graph_editing.py tests/test_projects_citations.py tests/test_v4_migration.py tests/test_backups.py tests/test_openapi_sync.py tests/test_workspace.py && npm run security:check"
  exitCode: 0
  passed: true
  summary: "Ruff check/format (103 files) + ESLint/Prettier (0 errors) + build (1.91s) + Vitest 9 files (23/23) + Node tests (47/47) + full pytest (283 passed before updating 3 hardcoded ==3 assertions, then 73/73 passed in targeted rerun) + security:check (73 lockfile hashes, Ruff S-rules, 23/23 security tests)"
  verdict: "PASS"
  timestamp: "2026-12-19T18:11:01Z"
---
Verified `W-02` (`DATABASE_VERSION = 4`, `SCHEMA_VERSION = "4.0"`, additive `node_visualizations` / `paper_reading_state` / `paper_notes` tables, `R1` compatibility mapping, `Anchor` `role`/`precision`, `PremiseGroup` edge persistence, OpenAPI TypeScript codegen, and `visualizations/` SHA-256 + `AXENC1` backup/migration round-trips). Live macOS LaunchAgent workspace was not migrated in this run.
