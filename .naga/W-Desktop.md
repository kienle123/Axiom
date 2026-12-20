---
id: W-Desktop
label: "W-Desktop (M9) · Hardened Electron Desktop Shell (DEC-003)"
kind: task
status: done
agent: "fullstack-agent"
date: "2026-12-18"
tags: [desktop, electron, macos, security, m9]
depends_on:
  - M5
  - M7
files:
  - electron/main.mjs
  - electron/security.mjs
  - electron/backend.mjs
  - electron/menu.mjs
  - electron/preload.cjs
  - electron-builder.yml
  - scripts/macos/build_desktop_icon.py
  - scripts/macos/install_desktop.py
  - tests/electron-security.test.mjs
---
## Rationale
Shipped the native Electron desktop shell (`M9` / `W-Desktop`, `DEC-003`) wrapping Axiom's loopback UI without weakening [security.py](../backend/api/security.py): reuses the installed macOS LaunchAgent (`axiomctl start --with-auth`, with local `.venv/bin/python -m backend.run` fallback), enforces sandboxed renderer + strict `will-navigate`/`will-redirect`/`will-download` origin containment and allowlisted `?view=visualize` & PDF child windows, adds macOS menu/Dock lifecycle (`Cmd+W` hides window, `Cmd+Q` quits shell while keeping LaunchAgent alive for `M7` MCP), packages `Axiom.app` with `desktop:dev` / `desktop:build` (including `DSK-001` strict `codesign` fix) and opt-in `install_desktop.py`, and adds `tests/electron-security.test.mjs`.

## Acceptance
- `tests/electron-security.test.mjs` verifies navigation containment, origin allowlists, child window policies, and token redaction.
- `npm run desktop:build` produces a strictly signed `Axiom.app` (`codesign --verify --deep --strict`).
