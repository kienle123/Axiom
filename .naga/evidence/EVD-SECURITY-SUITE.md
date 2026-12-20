---
id: EVD-SECURITY-SUITE
label: "EVD · Security Regression, Seatbelt & Hash-Pinning Verification"
kind: evidence
status: done
agent: "security-agent"
date: "2026-12-05"
commitSha: "36456fd"
verified_by_targets:
  - M4
  - M5
  - M6
files:
  - tests/test_security.py
  - scripts/qa/security_check.py
  - .github/workflows/ci.yml
verification:
  command: "npm run security:check && .venv/bin/ruff check --select S backend scripts"
  exitCode: 0
  passed: true
  summary: "Ruff S clean, 73/73 requirements.lock hashes verified, Phase 1-4 security & Seatbelt PDF worker tests passed, GitHub CI green"
  verdict: "PASS"
  commitSha: "36456fd"
  timestamp: "2026-12-05T22:07:00Z"
---
Verified full security hardening across `tests/test_security.py`, `npm run security:check`, Dependabot security PRs (`#10` merged), and GitHub Actions CI.
