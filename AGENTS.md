# Axiom Agent Instructions

All coding agents operating in this repository must follow these project rules.

## 1. Mandatory Issue Tracking (`PROJECT/ISSUES.md`)

- **Log every discovered bug, regression, runtime error, or verified fix** into [PROJECT/ISSUES.md](PROJECT/ISSUES.md) before concluding your work (covering extraction bugs, PDF parsing/worker errors, UI defects, and deployment failures — not just `EXT-*` heuristics).
- **Open issues:** Record reproduced bugs or blind spots under Section 2 (*Open Bugs & Failure Modes*) with severity, status, observed symptoms, and affected files.
- **Resolved issues:** Record completed fixes under Section 3 (*Resolved Issues & Provenance*) with root cause, commit hash (or `pending commit`), modified modules, and regression tests, and update the `Last updated:` line at the top of the file.

## 2. Companion Project Ledgers

- **[PROJECT/DECISIONS.md](PROJECT/DECISIONS.md):** Record architectural or UX decisions with explicit user provenance (`Decided by`) rather than conflating user choices with agent diagnosis.
- **[PROJECT/MILESTONES.md](PROJECT/MILESTONES.md):** Keep milestone, deployment, and `W-*` work-graph statuses accurate when work packages land.
- **[.naga/](.naga) project graph:** Whenever you update [PROJECT/MILESTONES.md](PROJECT/MILESTONES.md), [PROJECT/DECISIONS.md](PROJECT/DECISIONS.md), or [PROJECT/ISSUES.md](PROJECT/ISSUES.md), mirror the status, dependencies, decision IDs, and verification evidence in `.naga/` (tasks in `.naga/*.md`, decisions in `.naga/decisions/`, issues in `.naga/issues/`, evidence in `.naga/evidence/`), and refresh the live `naga-graph` bridge if `.naga/bridge.json` is active. Keep `.naga/state.db*`, `.naga/events.jsonl`, and `.naga/bridge.json*` local and gitignored.
- **Security ledger:** Keep `PROJECT/SECURITY.md` strictly local and gitignored; public policy belongs in root [SECURITY.md](SECURITY.md).

## 3. Repository Privacy, Scientific Honesty & Verification

- **Privacy ([docs/PRIVACY.md](docs/PRIVACY.md)):** Use relative markdown links only in tracked docs and `PROJECT/` ledgers; never commit personal home-directory paths, API keys, auth tokens, or recovery keys. Never push `refs/codex/*` (push explicit branch names only).
- **Scientific honesty:** Preserve verbatim source passages/anchors and never mark extracted candidates or heuristic links as scientifically verified automatically.
- **Verification:** Run the relevant lint, type/build, unit/UI, and security checks (`ruff`, `pytest`, `npm run lint:frontend`, `npm run build`, `npm run test:ui`, `npm run test:frontend`, `tests/test_security.py`) after code changes.
