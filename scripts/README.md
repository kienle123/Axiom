# Project scripts

Run scripts from the repository root with `.venv/bin/python scripts/<path>.py`.

- Top-level scripts manage the macOS service (`macos_service.py`), build the launcher (`build_macos_launcher.py`), verify backups (`backup_workspace.py`), generate OpenAPI schemas (`generate_openapi.py`), and audit the CPU / semantic pipelines.
- `backup_workspace.py` verifies a backup ZIP and can extract it into a new directory without replacing the working library; see `docs/BACKUPS.md`.
- `qa/verify.py` is the unified QA and verification CLI:
  - `verify.py serve --fixture {navigation,graph-editing,structure,cpu,rendering,backups,zotero}` runs isolated `/tmp` browser QA servers without touching the installed research database.
  - `verify.py verify-install [--install] [--account ...]` checks schema v3 integrity, snapshot preservation, PDF SHA-256 hashes, and `/api/health`.
  - `verify.py audit-upgrade --source-data ...` dry-runs upgrades on an isolated archive copy.
  - `verify.py audit-extractions [--port 8001]` exercises fresh offline extractions against a running QA server.
- `qa/check-*.mjs` contains Node browser navigation & layout assertions.

Generated reports, screenshots, downloaded source snapshots, and verification JSON belong in `output/`.

The macOS release payload excludes `qa/` and `maintenance/`; these tools depend on checkout-only fixtures and do not need to ship with the app.
