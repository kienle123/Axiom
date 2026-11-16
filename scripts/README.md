# Project scripts

Run scripts from the repository root with `.venv/bin/python scripts/<path>.py`.

- Top-level scripts manage the macOS service, build the launcher, and run the CPU pipeline audit.
- `backup_workspace.py` verifies a backup ZIP and can extract it into a new directory without replacing the working library; see `docs/BACKUPS.md`.
- `qa/` contains browser QA servers and fixtures. They use isolated temporary workspaces and may require PDFs or source snapshots retained in `data/` or `output/`.
- `maintenance/` contains optional verification utilities. Use `scripts/macos_service.py install --takeover-existing` for routine installation.

Generated reports, screenshots, downloaded source snapshots, and verification JSON belong in `output/`. Python source belongs here, in `backend/`, or in `tests/`.

The macOS release payload excludes `qa/` and `maintenance/`; these tools depend on checkout-only fixtures and do not need to ship with the app.
