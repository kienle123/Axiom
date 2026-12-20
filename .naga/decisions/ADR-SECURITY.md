---
id: ADR-SECURITY
label: "ADR-SECURITY · Single-user loopback-only security boundary & client-side backup crypto"
kind: decision
status: done
agent: "User (project owner)"
date: "2026-12-04"
commitSha: "36456fd"
governs:
  - M5
  - M6
  - M7
  - W-Desktop
  - OPS-LAUNCHAGENT
files:
  - backend/api/security.py
  - backend/core/auth.py
  - backend/core/pdf_worker.py
  - backend/workspace/backup_crypto.py
  - SECURITY.md
---
## Rationale
Axiom runs strictly as a single-user loopback service (`127.0.0.1`) guarded by per-workspace session tokens, CSRF/Host/Origin/Fetch-Metadata checks, macOS Keychain API keys, env-scrubbed + Seatbelt-sandboxed PDF workers, and `AXENC1` client-side encrypted Google Drive backups.

## Alternatives
- Unauthenticated localhost API with plaintext `.env` secrets and unencrypted cloud ZIP backups.
- Exposing multi-user network bindings (`0.0.0.0`).
