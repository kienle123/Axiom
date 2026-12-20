#!/usr/bin/env python3
"""Opt-in installer for the built Axiom Electron desktop app bundle."""

from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESKTOP_BUNDLE_ID = "local.axiom.desktop"
REPLACEABLE_BUNDLE_IDS = {"local.axiom.launcher", DESKTOP_BUNDLE_ID}


def find_built_bundle(root: Path = ROOT) -> Path:
    candidates = [
        root / "output/desktop/mac-arm64/Axiom.app",
        root / "output/desktop/mac/Axiom.app",
        root / "output/desktop/mac-universal/Axiom.app",
    ]
    for candidate in candidates:
        if (candidate / "Contents/Info.plist").is_file():
            return candidate
    raise RuntimeError(
        "Built Electron bundle not found under output/desktop/. Run npm run desktop:build first."
    )


def sign_bundle(bundle: Path) -> Path:
    info_path = bundle / "Contents/Info.plist"
    if not info_path.is_file():
        raise RuntimeError(f"Missing Info.plist in {bundle}")
    info = plistlib.loads(info_path.read_bytes())
    if info.get("CFBundleIdentifier") != DESKTOP_BUNDLE_ID:
        raise RuntimeError(f"Unrecognized desktop bundle identifier: {info.get('CFBundleIdentifier')!r}")
    subprocess.run(  # noqa: S603
        ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(bundle)],
        check=True,
    )
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)  # noqa: S603
    print(f"Ad-hoc signed and verified {bundle}")
    return bundle


def install_bundle(bundle: Path, applications: Path) -> Path:
    info_path = bundle / "Contents/Info.plist"
    if not info_path.is_file():
        raise RuntimeError(f"Missing Info.plist in {bundle}")
    info = plistlib.loads(info_path.read_bytes())
    if info.get("CFBundleIdentifier") != DESKTOP_BUNDLE_ID:
        raise RuntimeError(f"Unrecognized desktop bundle identifier: {info.get('CFBundleIdentifier')!r}")

    control = Path.home() / "Library/Application Support/Axiom/axiomctl"
    if not control.is_file():
        raise RuntimeError("Install the Axiom background service before installing the desktop app")

    target = applications / "Axiom.app"
    if target.exists():
        existing = plistlib.loads((target / "Contents/Info.plist").read_bytes())
        if existing.get("CFBundleIdentifier") not in REPLACEABLE_BUNDLE_IDS:
            raise RuntimeError("Another application named Axiom already exists; it was not changed")

    applications.mkdir(parents=True, exist_ok=True)
    staged = applications / f".Axiom-desktop-install-{uuid.uuid4().hex}.app"
    shutil.copytree(bundle, staged, symlinks=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(staged)], check=True)  # noqa: S603

    previous = None
    try:
        if target.exists():
            previous = applications / f".Axiom-previous-{uuid.uuid4().hex}.app"
            target.rename(previous)
        staged.rename(target)
    except Exception:
        if previous and previous.exists() and not target.exists():
            previous.rename(target)
        raise

    print(f"Installed {target}")
    if previous:
        print(f"Previous bundle retained at {previous}")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, help="Path to built Axiom.app")
    parser.add_argument(
        "--applications",
        type=Path,
        default=Path("/Applications"),
        help="Destination Applications directory (default: /Applications)",
    )
    parser.add_argument(
        "--sign-only",
        action="store_true",
        help="Ad-hoc sign and verify the built bundle under output/desktop/ without installing",
    )
    parser.add_argument("--open", action="store_true", help="Launch the installed application")
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        parser.error("The desktop app installer requires macOS")
    try:
        bundle = args.bundle.resolve() if args.bundle else find_built_bundle()
        if args.sign_only:
            sign_bundle(bundle)
            return 0
        installed = install_bundle(bundle, args.applications.resolve())
        if args.open:
            subprocess.run(["/usr/bin/open", str(installed)], check=True)  # noqa: S603
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Axiom desktop install: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
