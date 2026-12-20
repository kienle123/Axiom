---
id: POL-PRIVACY
label: "POL · Repository Privacy Hygiene (Relative Paths & Zero Secrets)"
kind: policy
status: done
agent: "security-agent"
date: "2026-12-02"
enforced_by: gate
applies_when: "Every commit or update to tracked docs, specs, milestones, or tests."
governs:
  - M6
  - W-00
  - W-02
files:
  - docs/PRIVACY.md
  - tests/test_security.py
  - PROJECT/MILESTONES.md
---
Keep local papers, databases, `.env` credentials, backups, and personal `/Users/<account>` filesystem paths out of tracked files and Git history; use repository-relative links in `PROJECT/` and `docs/` and neutral commit attribution (`Axiom contributors <contributors@example.invalid>`).
