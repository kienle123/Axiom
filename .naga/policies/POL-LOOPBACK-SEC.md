---
id: POL-LOOPBACK-SEC
label: "POL · Loopback Boundary, Session/CSRF Auth, Seatbelt Worker & Hash Pinning"
kind: policy
status: done
agent: "security-agent"
date: "2026-12-04"
enforced_by: code
applies_when: "Any change to API routes, PDF parsing/rendering, external HTTP clients, dependencies, or backups."
governs:
  - M5
  - M6
  - M7
  - W-Desktop
  - W-05
  - W-11
files:
  - backend/api/security.py
  - backend/core/auth.py
  - backend/core/pdf_worker.py
  - backend/workspace/backup_crypto.py
  - electron/security.mjs
  - requirements.lock
  - SECURITY.md
---
Bind HTTP exclusively to `127.0.0.1` with Host/Origin/Fetch-Metadata/CSRF/session checks; isolate all PyMuPDF work in env-scrubbed `pdf_worker.py` subprocesses (`rlimits`, 16 MP cap, macOS Seatbelt); require explicit user consent before LLM/arXiv/model network transmission; enforce SHA-256 hash-pinned installs (`--require-hashes`).
