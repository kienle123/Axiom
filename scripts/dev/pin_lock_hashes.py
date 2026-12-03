#!/usr/bin/env python3
"""Fetch official PyPI SHA-256 hashes for every entry in requirements.lock."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK_FILE = ROOT / "requirements.lock"
_PINNED_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s;#]+)$")
_URL_HASH_RE = re.compile(r"^(.+?\s+@\s+https://\S+?)(?:#sha256=([0-9a-f]{64}))?$")


def _fetch_pypi_sha256s(package: str, version: str) -> list[str]:
    url = f"https://pypi.org/pypi/{urllib.parse.quote(package)}/{urllib.parse.quote(version)}/json"
    if not url.startswith("https://pypi.org/"):
        raise ValueError(f"Unexpected PyPI URL: {url}")
    req = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "axiom-lock-pinner/1.0"}
    )
    with urllib.request.urlopen(req, timeout=20) as response:  # noqa: S310
        payload = json.load(response)
    release_files = payload.get("releases", {}).get(version) or payload.get("urls") or []
    digests = sorted(
        {
            entry["digests"]["sha256"]
            for entry in release_files
            if isinstance(entry, dict)
            and isinstance(entry.get("digests"), dict)
            and isinstance(entry["digests"].get("sha256"), str)
        }
    )
    if not digests:
        raise RuntimeError(f"No SHA-256 digests found on PyPI for {package}=={version}")
    return digests


def _collapse_logical_lines(text: str) -> list[tuple[str, list[str]]]:
    entries: list[tuple[str, list[str]]] = []
    current = ""
    current_hashes: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        continuing = line.endswith("\\")
        part = line[:-1].strip() if continuing else line
        if part.startswith("--hash=sha256:"):
            current_hashes.append(part.removeprefix("--hash=sha256:"))
        else:
            current = f"{current} {part}".strip() if current else part
        if not continuing and current:
            entries.append((current, current_hashes))
            current = ""
            current_hashes = []
    if current:
        entries.append((current, current_hashes))
    return entries


def pin_lockfile(lock_path: Path = LOCK_FILE) -> int:
    """Rewrite requirements.lock with deterministic --hash=sha256:... continuation lines."""
    entries = _collapse_logical_lines(lock_path.read_text(encoding="utf-8"))
    rendered: list[str] = []
    for entry, existing_hashes in entries:
        match_pin = _PINNED_RE.fullmatch(entry)
        if match_pin:
            pkg, ver = match_pin.groups()
            digests = _fetch_pypi_sha256s(pkg, ver)
        else:
            match_url = _URL_HASH_RE.fullmatch(entry)
            if not match_url:
                raise ValueError(f"Unsupported requirement line in {lock_path}: {entry}")
            base_spec, url_digest = match_url.groups()
            entry = base_spec
            digests = sorted({*(existing_hashes or []), *([url_digest] if url_digest else [])})
            if not digests:
                raise ValueError(f"Direct URL dependency must carry a SHA-256 digest: {entry}")
        rendered.append(f"{entry} \\")
        for idx, digest in enumerate(digests):
            suffix = " \\" if idx < len(digests) - 1 else ""
            rendered.append(f"    --hash=sha256:{digest}{suffix}")
    lock_path.write_text("\n".join(rendered) + "\n", encoding="utf-8")
    return len(entries)


def main() -> None:
    count = pin_lockfile()
    print(f"Pinned SHA-256 hashes for {count} requirement entries in {LOCK_FILE.name}")


if __name__ == "__main__":
    main()
