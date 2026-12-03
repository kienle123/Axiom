"""Release packaging, LaunchAgent definitions, path layout, and pruning for macOS service."""

import hashlib
import json
import os
import platform
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from backend.core.config import get_config as get_core_config
from backend.core.locations import SERVICE_LABEL

_SERVICE_CFG = get_core_config().service
DEFAULT_PORT = _SERVICE_CFG.default_port
KEEP_RELEASES = _SERVICE_CFG.keep_releases
KEEP_UPDATE_BACKUPS = _SERVICE_CFG.keep_update_backups


@dataclass(frozen=True)
class Locations:
    user_home: Path

    @property
    def base(self):
        return self.user_home / "Library" / "Application Support" / "Axiom"

    @property
    def data(self):
        return self.base / "data"

    @property
    def config(self):
        return self.base / "config" / ".env"

    @property
    def logs(self):
        return self.user_home / "Library" / "Logs" / "Axiom"

    @property
    def agent(self):
        return self.user_home / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"

    @property
    def metadata(self):
        return self.base / "service.json"

    @property
    def launcher(self):
        return self.base / "axiomctl"

    @property
    def domain(self):
        return f"gui/{os.getuid()}"

    @property
    def target(self):
        return f"{self.domain}/{SERVICE_LABEL}"


def atomic_write(path: Path, content: bytes):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        temporary.chmod(0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def payload_files(source: Path):
    for folder in ("backend", "frontend/dist", "examples", "scripts"):
        directory = source / folder
        if not directory.is_dir():
            raise RuntimeError(f"Required application component missing: {folder}")
        for path in sorted(directory.rglob("*")):
            if folder == "scripts" and path.relative_to(directory).parts[0] in {"qa", "maintenance", "dev"}:
                continue
            if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store":
                if path.is_symlink():
                    raise RuntimeError(f"Refusing a symlink in application payload: {path}")
                yield path
    for name in ("requirements.txt", "requirements.lock"):
        path = source / name
        if not path.is_file():
            raise RuntimeError(f"Missing {name}")
        yield path


def release_path(source: Path, locations: Locations):
    digest = hashlib.sha256()
    digest.update(f"{sys.version}|{sys.base_prefix}|{platform.machine()}".encode())
    for path in payload_files(source):
        digest.update(str(path.relative_to(source)).encode())
        digest.update(path.read_bytes())
    return locations.base / "releases" / digest.hexdigest()[:20]


def source_workspace(source: Path, explicit: Path | None = None):
    configured = (
        explicit or os.environ.get("AXIOM_DATA_DIR") or dotenv_values(source / ".env").get("AXIOM_DATA_DIR")
    )
    if configured:
        path = Path(configured).expanduser()
        return (path if path.is_absolute() else source / path).resolve()
    return source / "data"


def launch_agent(locations: Locations, release: Path, port: int):
    return {
        "Label": SERVICE_LABEL,
        "ProgramArguments": [
            str(release / ".venv" / "bin" / "python"),
            "-m",
            "backend.run",
            "--data-dir",
            str(locations.data),
            "--env-file",
            str(locations.config),
            "--log-dir",
            str(locations.logs),
            "--port",
            str(port),
        ],
        "WorkingDirectory": str(release),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "ExitTimeOut": 30,
        "ProcessType": "Background",
        "Umask": 0o077,
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", "AXIOM_SERVICE": "1"},
        "StandardOutPath": str(locations.logs / "launchd.stdout.log"),
        "StandardErrorPath": str(locations.logs / "launchd.stderr.log"),
    }


def launcher_script(release: Path):
    python = shlex.quote(str(release / ".venv" / "bin" / "python"))
    manager = shlex.quote(str(release / "scripts" / "macos" / "service.py"))
    return f'#!/bin/sh\nset -eu\nexec {python} {manager} "$@"\n'.encode()


def metadata(locations):
    return json.loads(locations.metadata.read_text()) if locations.metadata.is_file() else {}


def _run(arguments, *, cwd=None):
    return subprocess.run(  # noqa: S603
        [str(x) for x in arguments],
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def prepare_release(source: Path, release: Path):
    ready = release / "installed.json"
    if ready.is_file() and (release / ".venv" / "bin" / "python").is_file():
        print("Verified application release already installed.", flush=True)
        return
    if release.exists():
        # Only incomplete installer-owned releases (no ready marker) are disposable.
        shutil.rmtree(release)
    release.mkdir(parents=True, mode=0o700)
    for path in payload_files(source):
        target = release / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    print("Creating the independent Python environment…", flush=True)
    _run([sys.executable, "-m", "venv", str(release / ".venv")])
    print("Installing the pinned runtime dependencies…", flush=True)
    _run(
        [
            release / ".venv" / "bin" / "python",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "--no-deps",
            "--require-hashes",
            "-r",
            release / "requirements.lock",
        ]
    )
    # Do not echo environment/configuration or a provider's credentials.
    print("Runtime dependencies installed.", flush=True)
    _run(
        [
            release / ".venv" / "bin" / "python",
            "-c",
            "from backend.main import create_app; import uvicorn, pymupdf; from backend.extraction.local_nlp import engine; engine()",
        ],
        cwd=release,
    )
    atomic_write(
        ready,
        json.dumps(
            {"source": str(source), "python": sys.version, "installed_at": time.time()}, indent=2
        ).encode(),
    )


def active_release_path(locations: Locations) -> Path:
    """Resolve and cross-check the currently active release directory."""
    releases_root = (locations.base / "releases").resolve()
    saved_release = metadata(locations).get("release")
    plist_release = None
    if locations.agent.is_file():
        plist_release = plistlib.loads(locations.agent.read_bytes()).get("WorkingDirectory")

    if saved_release and plist_release and Path(saved_release).resolve() != Path(plist_release).resolve():
        raise RuntimeError(
            "service.json and the launchd agent point to different Axiom releases; refusing to prune releases"
        )

    raw_release = saved_release or plist_release
    if not raw_release:
        raise RuntimeError("Cannot determine the active Axiom release; refusing to prune releases")

    active = Path(raw_release).resolve()
    if active.parent != releases_root or not active.is_dir():
        raise RuntimeError("Cannot determine the active Axiom release; refusing to prune releases")
    return active


def prune_releases(locations: Locations, active_release: Path, *, keep: int = KEEP_RELEASES) -> list[Path]:
    """Remove stale release directories while always preserving the active release."""
    releases_dir = locations.base / "releases"
    if not releases_dir.is_dir():
        return []
    active = active_release.resolve()
    candidates = [
        path
        for path in releases_dir.iterdir()
        if not path.is_symlink() and path.is_dir() and path.resolve() != active
    ]
    candidates.sort(key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)
    retain_others = max(keep - 1, 0)
    removed: list[Path] = []
    for path in candidates[retain_others:]:
        shutil.rmtree(path)
        removed.append(path)
    return removed


def prune_update_backups(locations: Locations, *, keep: int = KEEP_UPDATE_BACKUPS) -> list[Path]:
    """Rotate pre-update SQLite snapshots without touching milestone or failure backups."""
    backups_dir = locations.data / "backups"
    if not backups_dir.is_dir():
        return []
    snapshots = [
        path
        for path in backups_dir.glob("before-service-update-*.sqlite")
        if not path.is_symlink() and path.is_file()
    ]
    snapshots.sort(key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)
    retain = max(keep, 0)
    removed: list[Path] = []
    for path in snapshots[retain:]:
        path.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            if not sidecar.is_symlink() and sidecar.is_file():
                sidecar.unlink(missing_ok=True)
        removed.append(path)
    for suffix in ("-wal", "-shm"):
        for sidecar in backups_dir.glob(f"before-service-update-*.sqlite{suffix}"):
            if sidecar.is_symlink() or not sidecar.is_file():
                continue
            base = sidecar.with_name(sidecar.name[: -len(suffix)])
            if not base.exists():
                sidecar.unlink(missing_ok=True)
    return removed
