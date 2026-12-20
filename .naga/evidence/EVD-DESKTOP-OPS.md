---
id: EVD-DESKTOP-OPS
label: "EVD · Electron Desktop Security, PDF Worker Isolation & Live LaunchAgent"
kind: evidence
status: done
agent: "verifier"
date: "2026-12-18"
verified_by_targets:
  - W-Desktop
  - OPS-LAUNCHAGENT
files:
  - tests/electron-security.test.mjs
  - tests/test_security.py
  - electron/security.mjs
  - backend/core/pdf_worker.py
  - scripts/macos/install_desktop.py
verification:
  command: "node --test tests/electron-security.test.mjs && .venv/bin/python -m pytest -q tests/test_security.py"
  exitCode: 0
  passed: true
  summary: "8/8 Electron security tests passed + 23/23 security pytest tests passed (including EXT-015 PDF worker stdout isolation); live LaunchAgent on release ec3f0d79e12095d48dbb"
  verdict: "PASS"
  timestamp: "2026-12-18T17:45:00Z"
---
Verified Electron shell sandboxing, origin containment, child-window allowlists, and secret redaction (`8/8` in `tests/electron-security.test.mjs`), `EXT-015` PDF worker stdout isolation + Phase 1–4 loopback/Seatbelt guards (`23/23` in `tests/test_security.py`), `DSK-001` strict `codesign` fix, and live LaunchAgent deployment on release `ec3f0d79e12095d48dbb` (`PROJECT/MILESTONES.md`, `PROJECT/ISSUES.md`).
