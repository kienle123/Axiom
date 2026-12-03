#!/usr/bin/env python3
"""Build a native Applications-folder launcher for the installed Axiom service."""

import argparse
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE_ID = "local.axiom.launcher"


def run(arguments, *, env=None):
    subprocess.run([str(x) for x in arguments], check=True, env=env)  # noqa: S603


def build(output: Path):
    if output.exists():
        raise RuntimeError(f"Build output already exists: {output}. Choose a new output path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".axiom-build-", dir=output.parent) as stage:
        staged = Path(stage) / "Axiom.app"
        build_payload(staged)
        staged.rename(output)
    return output


def build_payload(output: Path):
    (output / "Contents/MacOS").mkdir(parents=True)
    (output / "Contents/Resources").mkdir()
    with tempfile.TemporaryDirectory(prefix="axiom-icon-") as directory:
        work = Path(directory)
        binary, original = work / "draw-icon", work / "original.png"
        env = {**os.environ, "CLANG_MODULE_CACHE_PATH": str(work / "clang-cache")}
        run(
            [
                "/usr/bin/xcrun",
                "clang",
                "-fobjc-arc",
                "-framework",
                "AppKit",
                ROOT / "scripts/macos/Launcher.m",
                "-o",
                output / "Contents/MacOS/Axiom",
            ],
            env=env,
        )
        run(
            [
                "/usr/bin/xcrun",
                "clang",
                "-fobjc-arc",
                "-framework",
                "AppKit",
                ROOT / "scripts/macos/LauncherIcon.m",
                "-o",
                binary,
            ],
            env=env,
        )
        run([binary, original])
        # Modern macOS ICNS containers support PNG payloads at native resolutions.
        # Include both 512px and Retina 1024px representations.
        small = work / "512.png"
        run(["/usr/bin/sips", "-z", "512", "512", original, "--out", small])
        icon = output / "Contents/Resources/Axiom.icns"
        chunks = b"".join(
            kind + struct.pack(">I", len(png) + 8) + png
            for kind, png in ((b"ic09", small.read_bytes()), (b"ic10", original.read_bytes()))
        )
        icon.write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)
        run(["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", icon])
    info_file = output / "Contents/Info.plist"
    info = {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": "Axiom",
        "CFBundleDisplayName": "Axiom",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleVersion": "1",
        "CFBundleIconFile": "Axiom.icns",
        "CFBundleExecutable": "Axiom",
        "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "Axiom local research workspace",
    }
    info_file.write_bytes(plistlib.dumps(info))
    run(["/usr/bin/codesign", "--force", "--deep", "--options", "runtime", "--sign", "-", output])
    run(["/usr/bin/codesign", "--verify", "--deep", "--strict", output])
    return output


def install(bundle: Path, applications: Path):
    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    if info.get("CFBundleIdentifier") != BUNDLE_ID:
        raise RuntimeError("Unrecognized launcher bundle")
    control = Path.home() / "Library/Application Support/Axiom/axiomctl"
    if not control.is_file():
        raise RuntimeError("Install the Axiom background service before installing its launcher")
    target = applications / "Axiom.app"
    if target.exists():
        existing = plistlib.loads((target / "Contents/Info.plist").read_bytes())
        if existing.get("CFBundleIdentifier") != BUNDLE_ID:
            raise RuntimeError("Another application named Axiom already exists; it was not changed")
    applications.mkdir(parents=True, exist_ok=True)
    staged = applications / f".Axiom-install-{uuid.uuid4().hex}.app"
    shutil.copytree(bundle, staged, symlinks=True)
    run(["/usr/bin/codesign", "--verify", "--deep", "--strict", staged])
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
        print(f"Previous launcher retained at {previous}")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output/Axiom.app")
    parser.add_argument("--install", type=Path, metavar="APPLICATIONS_DIRECTORY")
    parser.add_argument("--existing-bundle", type=Path)
    parser.add_argument("--open", action="store_true", help="Open the resulting application")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("The Applications launcher requires macOS")
    try:
        bundle = args.existing_bundle or build(args.output.resolve())
        if args.install:
            bundle = install(bundle.resolve(), args.install.resolve())
        else:
            print(f"Built {bundle}")
        if args.open:
            run(["/usr/bin/open", bundle])
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Axiom launcher: {exc}\n")


if __name__ == "__main__":
    main()
