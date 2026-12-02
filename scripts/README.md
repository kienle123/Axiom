# Project scripts

Run scripts from the repository root with `.venv/bin/python scripts/<folder>/<script>.py`.

- `macos/`: macOS service and launcher tooling (`service.py`, `releases.py`, `credentials.py`, `build_launcher.py`, `Launcher.m`, `LauncherIcon.m`).
- `ops/`: workspace operations (`backup_workspace.py`, `run-local.sh`); see `docs/BACKUPS.md`.
- `dev/`: developer audits and schema utilities (`generate_openapi.py`, `audit_cpu_pipeline.py`, `audit_semantic_retrieval.py`).
- `qa/`: isolated browser QA and verification CLI (`verify.py`, `check-*.mjs`):
  - `verify.py serve --fixture {navigation,graph-editing,structure,cpu,rendering,backups,zotero}` runs isolated `/tmp` browser QA servers without touching the installed research database.
  - `verify.py verify-install [--install] [--account ...]` checks schema v3 integrity, snapshot preservation, PDF SHA-256 hashes, and `/api/health`.
  - `verify.py audit-upgrade --source-data ...` dry-runs upgrades on an isolated archive copy.
  - `verify.py audit-extractions [--port 8001]` exercises fresh offline extractions against a running QA server.

Generated reports, screenshots, downloaded source snapshots, and verification JSON belong in `output/`.

The macOS release payload excludes `qa/`, `maintenance/`, and `dev/`; these tools depend on checkout-only fixtures and do not need to ship with the app.
