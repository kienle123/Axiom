---
id: OPS-LAUNCHAGENT
label: "OPS · Local macOS Service Deployment (Live LaunchAgent)"
kind: task
status: done
agent: "ops"
date: "2026-12-19"
tags: [ops, macos, service]
depends_on:
  - M6
  - M7
files:
  - scripts/macos/service.py
  - scripts/macos/releases.py
  - backend/core/pdf_worker.py
  - docs/LOCAL_SERVICE.md
---
## Rationale
Redeployed the local macOS LaunchAgent to live release `900f7ce3437bb75c44b3` running the `W-02` unified SQLite `v4` schema (`DATABASE_VERSION = 4`, `SCHEMA_VERSION = "4.0"`), `W-01` reading UX, macOS Seatbelt PDF worker, `EXT-015` stdout isolation fix in `backend/core/pdf_worker.py`, and `M7` loopback MCP server.

## Acceptance
- Live LaunchAgent running release `900f7ce3437bb75c44b3` (`healthy: true`, `DATABASE_VERSION = 4`, `SCHEMA_VERSION = "4.0"`) with automatic `0600` `before-schema-4-*.sqlite` snapshot and preserved workspace counts (`PROJECT/MILESTONES.md`).
