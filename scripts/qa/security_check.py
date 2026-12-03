#!/usr/bin/env python3
"""Run local repository security checks: lockfile hash verification, Ruff S-rules, and security tests."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HASH_LINE_RE = re.compile(r"^--hash=sha256:[0-9a-f]{64}$")


def verify_lockfile_hashes(lock_path: Path, releases_path: Path) -> None:
    """Confirm every requirement entry carries at least one SHA-256 hash and releases.py requires them."""
    entries: list[tuple[str, list[str]]] = []
    current = ""
    hashes: list[str] = []
    for raw_line in lock_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        continuing = line.endswith("\\")
        part = line[:-1].strip() if continuing else line
        if part.startswith("--hash="):
            if not _HASH_LINE_RE.fullmatch(part):
                raise ValueError(f"Malformed hash line in {lock_path.name}: {part}")
            hashes.append(part)
        else:
            current = f"{current} {part}".strip() if current else part
        if not continuing and current:
            entries.append((current, hashes))
            current = ""
            hashes = []
    if current:
        entries.append((current, hashes))
    if not entries:
        raise ValueError(f"{lock_path.name} has no requirement entries")
    missing = [spec for spec, item_hashes in entries if not item_hashes]
    if missing:
        raise ValueError(
            f"{len(missing)} entries in {lock_path.name} lack --hash=sha256: lines: {missing[:3]}"
        )
    releases_text = releases_path.read_text(encoding="utf-8")
    if '"--require-hashes"' not in releases_text or '"--no-deps"' not in releases_text:
        raise ValueError("scripts/macos/releases.py does not enforce --require-hashes --no-deps")
    print(f"[PASS] Verified SHA-256 hashes on all {len(entries)} entries in {lock_path.name}")


def _run_checked(label: str, cmd: list[str]) -> int:
    print(f"[RUN] {label}")
    proc = subprocess.run(cmd, cwd=ROOT, check=False)  # noqa: S603
    if proc.returncode != 0:
        print(f"[FAIL] {label} exited with {proc.returncode}", file=sys.stderr)
        return proc.returncode
    print(f"[PASS] {label}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--online", action="store_true", help="Include online CVE checks (npm audit / pip-audit)"
    )
    args = parser.parse_args(argv)

    try:
        verify_lockfile_hashes(ROOT / "requirements.lock", ROOT / "scripts/macos/releases.py")
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    python_bin = str(ROOT / ".venv/bin/python") if (ROOT / ".venv/bin/python").is_file() else sys.executable
    ruff_bin = str(ROOT / ".venv/bin/ruff") if (ROOT / ".venv/bin/ruff").is_file() else shutil.which("ruff")
    if not ruff_bin:
        print("[FAIL] ruff executable not found", file=sys.stderr)
        return 1

    rc = _run_checked(
        "Ruff Bandit (S) rules", [ruff_bin, "check", "--select", "S", "backend", "scripts", "tests"]
    )
    if rc != 0:
        return rc

    rc = _run_checked(
        "Security regression tests", [python_bin, "-m", "pytest", "-q", "tests/test_security.py"]
    )
    if rc != 0:
        return rc

    gitleaks_bin = shutil.which("gitleaks")
    if gitleaks_bin:
        rc = _run_checked(
            "Gitleaks secret scan", [gitleaks_bin, "detect", "--no-banner", "--redact", "--source", str(ROOT)]
        )
        if rc != 0:
            return rc
    else:
        print("[SKIP] gitleaks not installed")

    if args.online:
        npm_bin = shutil.which("npm")
        if npm_bin:
            rc = _run_checked("npm audit (--omit=dev)", [npm_bin, "audit", "--omit=dev"])
            if rc != 0:
                return rc
        else:
            print("[SKIP] npm not installed")
        pip_audit_bin = shutil.which("pip-audit") or (
            str(ROOT / ".venv/bin/pip-audit") if (ROOT / ".venv/bin/pip-audit").is_file() else None
        )
        if pip_audit_bin:
            rc = _run_checked("pip-audit", [pip_audit_bin, "-r", "requirements.lock", "--no-deps"])
            if rc != 0:
                return rc
        else:
            print("[SKIP] pip-audit not installed")
    else:
        print("[SKIP] online scanners (npm audit / pip-audit); pass --online to run them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
