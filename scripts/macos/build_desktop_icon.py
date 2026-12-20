#!/usr/bin/env python3
"""Generate PNG and ICNS desktop icons for the Axiom Electron shell from LauncherIcon.m."""

from __future__ import annotations

import argparse
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(arguments: list[str | Path], *, env: dict[str, str] | None = None) -> None:
    subprocess.run([str(x) for x in arguments], check=True, env=env)  # noqa: S603


def build_icons(output_dir: Path) -> tuple[Path, Path]:
    if sys.platform != "darwin":
        raise RuntimeError("Desktop icon generation requires macOS")
    output_dir.mkdir(parents=True, exist_ok=True)
    png_path = output_dir / "icon.png"
    icns_path = output_dir / "Axiom.icns"

    with tempfile.TemporaryDirectory(prefix="axiom-desktop-icon-") as directory:
        work = Path(directory)
        binary = work / "draw-icon"
        env = {**os.environ, "CLANG_MODULE_CACHE_PATH": str(work / "clang-cache")}
        _run(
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
        _run([binary, png_path])
        small = work / "512.png"
        _run(["/usr/bin/sips", "-z", "512", "512", png_path, "--out", small])
        chunks = b"".join(
            kind + struct.pack(">I", len(png) + 8) + png
            for kind, png in ((b"ic09", small.read_bytes()), (b"ic10", png_path.read_bytes()))
        )
        icns_path.write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)
    return png_path, icns_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "output/desktop-assets",
        help="Directory where icon.png and Axiom.icns are written.",
    )
    args = parser.parse_args(argv)
    try:
        png_path, icns_path = build_icons(args.output_dir.resolve())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Axiom desktop icon: {exc}\n")
    print(f"Built {png_path} and {icns_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
