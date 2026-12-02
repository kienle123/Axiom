#!/usr/bin/env python3
"""Install/manage a private per-user launchd service. No root privileges required."""

import argparse
import contextlib
import getpass
import hashlib
import json
import os
import platform
import plistlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE_ROOT))
from dotenv import dotenv_values, set_key, unset_key

from backend.core.auth import (
    AUTH_HEADER,
    load_or_create_auth_token,
    read_auth_token,
    rotate_auth_token,
)
from backend.core.config import get_config as get_core_config
from backend.core.locations import SERVICE_LABEL
from backend.core.secrets import KEYCHAIN_ACCOUNT, delete_keychain_secret, set_keychain_secret
from backend.core.store import uid
from backend.run import workspace_lock
from backend.workspace.migration import (
    backup_database,
    inspect_workspace,
    migrate_workspace,
    restore_database,
    workspace_counts,
)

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


def execute(arguments, *, check=True, cwd=None):
    return subprocess.run(  # noqa: S603
        [str(x) for x in arguments],
        cwd=cwd,
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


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


def is_loaded(locations):
    return execute(["/bin/launchctl", "print", locations.target], check=False).returncode == 0


def health(port, *, token: str | None = None):
    try:
        # Do not route localhost health requests through an HTTP proxy.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        headers = {AUTH_HEADER: token} if token else {}
        request = urllib.request.Request(f"http://127.0.0.1:{port}/api/health", headers=headers)
        with opener.open(request, timeout=2) as response:
            return json.load(response)
    except (OSError, ValueError, urllib.error.URLError):
        return None


def wait_healthy(locations, port, *, previous_pid=None, seconds=35):
    deadline = time.monotonic() + seconds
    token = read_auth_token(locations.data)
    while time.monotonic() < deadline:
        status = health(port, token=token)
        if (
            status
            and status.get("application") == "axiom"
            and status.get("data_dir") == str(locations.data)
            and status.get("pid") != previous_pid
            and is_loaded(locations)
        ):
            return status
        time.sleep(0.25)
    raise RuntimeError(
        f"Service did not become healthy. Inspect {locations.logs / 'launchd.stderr.log'} and application.log"
    )


def listener_pids(port):
    result = execute(["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], check=False)
    if result.returncode not in (0, 1) or result.stderr.strip():
        raise RuntimeError(
            "Unable to establish port ownership; refusing to stop or migrate a possibly active workspace"
        )
    return sorted({int(x) for x in result.stdout.split() if x.isdigit()})


def wait_port_free(port):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        if not listener_pids(port):
            return
        time.sleep(0.25)
    raise RuntimeError(f"Port {port} remains occupied; no data was migrated")


@contextlib.contextmanager
def wait_workspace_lock(root, seconds=35):
    """A closed listener can precede final process exit and lock release."""
    deadline = time.monotonic() + seconds
    with contextlib.ExitStack() as stack:
        while True:
            try:
                stack.enter_context(workspace_lock(root))
                break
            except RuntimeError as exc:
                if "already open in another Axiom process" not in str(exc) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
        yield


def stop_legacy(source: Path, port: int, allow_takeover: bool):
    pids = listener_pids(port)
    if not pids:
        return
    if not allow_takeover:
        raise RuntimeError(
            f"Port {port} is occupied. Stop the existing app or use --takeover-existing to stop a verified Axiom development server."
        )
    if len(pids) != 1:
        raise RuntimeError("Multiple port owners; refusing automatic takeover")
    pid = pids[0]
    cwd = execute(["/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"]).stdout.splitlines()
    command = execute(["/bin/ps", "-p", str(pid), "-o", "command="]).stdout
    if f"n{source.resolve()}" not in cwd or not (
        "backend.main:app" in command or "backend.run" in command or "backend.main:create_app" in command
    ):
        raise RuntimeError(
            "The listener is not a verified Axiom process from this checkout. It was not stopped."
        )
    status = health(port, token=read_auth_token(source_workspace(source)))
    if not status or status.get("status") != "ok" or "schema_version" not in status:
        raise RuntimeError(
            "The existing listener did not identify as a healthy Axiom server; it was not stopped"
        )
    print(f"Stopping verified checkout server (PID {pid}) gracefully…", flush=True)
    os.kill(pid, signal.SIGTERM)
    wait_port_free(port)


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
    execute([sys.executable, "-m", "venv", str(release / ".venv")])
    print("Installing the pinned runtime dependencies…", flush=True)
    execute(
        [
            release / ".venv" / "bin" / "python",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "-r",
            release / "requirements.lock",
        ]
    )
    # Do not echo environment/configuration or a provider's credentials.
    print("Runtime dependencies installed.", flush=True)
    execute(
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


@contextlib.contextmanager
def installer_lock(locations):
    import fcntl

    locations.base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (locations.base / ".install.lock").open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another Axiom installation is in progress") from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def install(source: Path, locations: Locations, *, port=DEFAULT_PORT, explicit_data=None, takeover=False):
    release = release_path(source, locations)
    if not (source / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("Build the frontend with npm run build before installing")
    origin = source_workspace(source, explicit_data)
    with installer_lock(locations):
        prepare_release(source, release)  # Prepare everything before interrupting the app.
        for directory in (locations.base, locations.config.parent, locations.logs):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            directory.chmod(0o700)
        locations.agent.parent.mkdir(parents=True, exist_ok=True)
        for name in ("launchd.stdout.log", "launchd.stderr.log"):
            file = locations.logs / name
            file.touch(mode=0o600, exist_ok=True)
            file.chmod(0o600)
        was_loaded = is_loaded(locations)
        old_plist = locations.agent.read_bytes() if locations.agent.is_file() else None
        old_config = locations.config.read_bytes() if locations.config.exists() else None
        old_launcher = locations.launcher.read_bytes() if locations.launcher.exists() else None
        old_metadata = locations.metadata.read_bytes() if locations.metadata.exists() else None
        rollback_database = None
        try:
            if was_loaded:
                print("Stopping the installed service for a consistent workspace…", flush=True)
                execute(["/bin/launchctl", "bootout", locations.target])
                wait_port_free(metadata(locations).get("port", port))
            stop_legacy(source, port, takeover)
            print("Copying and verifying the research workspace…", flush=True)
            if (locations.data / "knowledge.sqlite").exists():
                # The installed workspace is authoritative on subsequent installs;
                # never reimport an older checkout snapshot over newer research.
                if not (
                    locations.metadata.is_file()
                    or (locations.data / "migration.json").is_file()
                    or origin == locations.data
                ):
                    raise RuntimeError(
                        "An unrecognized destination workspace already exists. Inspect it before selecting it; no research was overwritten."
                    )
                with wait_workspace_lock(locations.data):
                    report = {
                        "action": "preserved_installed_workspace",
                        "counts": inspect_workspace(locations.data),
                    }
            else:
                with wait_workspace_lock(origin):
                    report = migrate_workspace(origin, locations.data)
            if old_config is None:
                content = (
                    (source / ".env").read_bytes()
                    if (source / ".env").is_file()
                    else b"# Axiom private backend configuration\n"
                )
                atomic_write(locations.config, content)
            set_key(str(locations.config), "AXIOM_DATA_DIR", str(locations.data))
            set_key(str(locations.config), "AXIOM_PORT", str(port))
            locations.config.chmod(0o600)
            if old_plist is not None:
                rollback_database = locations.data / "backups" / f"before-service-update-{uid()}.sqlite"
                backup_database(locations.data / "knowledge.sqlite", rollback_database)
            atomic_write(locations.agent, plistlib.dumps(launch_agent(locations, release, port)))
            execute(["/usr/bin/plutil", "-lint", str(locations.agent)])
            execute(["/bin/launchctl", "enable", locations.target])
            execute(["/bin/launchctl", "bootstrap", locations.domain, str(locations.agent)])
            status = wait_healthy(locations, port)
            atomic_write(
                locations.metadata,
                json.dumps(
                    {
                        "label": SERVICE_LABEL,
                        "release": str(release),
                        "source_checkout": str(source),
                        "source_workspace": str(origin),
                        "port": port,
                        "data_dir": str(locations.data),
                        "installed_at": time.time(),
                    },
                    indent=2,
                ).encode(),
            )
            atomic_write(locations.launcher, launcher_script(release))
            locations.launcher.chmod(0o700)
        except Exception:
            if is_loaded(locations):
                execute(["/bin/launchctl", "bootout", locations.target], check=False)
                wait_port_free(port)
            if rollback_database and rollback_database.is_file():
                with wait_workspace_lock(locations.data):
                    failed_snapshot = locations.data / "backups" / f"failed-service-start-{uid()}.sqlite"
                    backup_database(locations.data / "knowledge.sqlite", failed_snapshot)
                    restore_database(rollback_database, locations.data / "knowledge.sqlite")
            if old_config is not None:
                atomic_write(locations.config, old_config)
            for path, previous in ((locations.launcher, old_launcher), (locations.metadata, old_metadata)):
                if previous is not None:
                    atomic_write(path, previous)
                    if path == locations.launcher:
                        path.chmod(0o700)
                else:
                    path.unlink(missing_ok=True)
            if old_plist is not None:
                atomic_write(locations.agent, old_plist)
                if was_loaded:
                    execute(
                        ["/bin/launchctl", "bootstrap", locations.domain, str(locations.agent)], check=False
                    )
            else:
                locations.agent.unlink(missing_ok=True)
            print(
                "Installation did not finish. Original research was retained; any verified migrated copy also remains available.",
                file=sys.stderr,
            )
            raise
        pruned_releases: list[Path] = []
        pruned_backups: list[Path] = []
        try:
            pruned_releases = prune_releases(locations, release)
            pruned_backups = prune_update_backups(locations)
        except OSError as exc:
            print(f"Warning: failed to prune old Axiom releases/backups: {exc}", file=sys.stderr)
        print(
            json.dumps(
                {
                    "installed": True,
                    "url": f"http://127.0.0.1:{port}",
                    "pid": status["pid"],
                    "data_dir": str(locations.data),
                    "logs": str(locations.logs),
                    "migration": report,
                    "pruned": {
                        "releases": len(pruned_releases),
                        "update_backups": len(pruned_backups),
                    },
                },
                indent=2,
            ),
            flush=True,
        )


def _strip_env_api_key(config_path: Path) -> bool:
    """Remove plaintext AXIOM_MODEL_API_KEY from an .env file while preserving 0o600 permissions."""
    if not config_path.is_file() or KEYCHAIN_ACCOUNT not in dotenv_values(config_path):
        return False
    unset_key(str(config_path), KEYCHAIN_ACCOUNT)
    config_path.chmod(0o600)
    return True


def store_api_key(locations: Locations, value: str) -> dict:
    """Store AXIOM_MODEL_API_KEY in macOS Keychain and strip any plaintext .env copy."""
    set_keychain_secret(value.strip(), KEYCHAIN_ACCOUNT)
    return {"stored": "keychain", "env_cleaned": _strip_env_api_key(locations.config)}


def migrate_api_key(locations: Locations, *, source: Path | None = None) -> dict:
    """Move AXIOM_MODEL_API_KEY from installed/source .env into macOS Keychain."""
    candidates = [locations.config]
    if source is not None:
        candidates.append(source / ".env")
    value = ""
    for candidate in candidates:
        if candidate.is_file():
            found = (dotenv_values(candidate).get(KEYCHAIN_ACCOUNT) or "").strip()
            if found:
                value = found
                break
    if not value:
        raise RuntimeError("No AXIOM_MODEL_API_KEY found in configuration .env files")
    set_keychain_secret(value, KEYCHAIN_ACCOUNT)
    env_cleaned = _strip_env_api_key(locations.config)
    return {"migrated": True, "stored": "keychain", "env_cleaned": env_cleaned}


def clear_api_key(locations: Locations) -> dict:
    """Delete AXIOM_MODEL_API_KEY from macOS Keychain and configuration .env."""
    keychain_removed = delete_keychain_secret(KEYCHAIN_ACCOUNT)
    env_cleaned = _strip_env_api_key(locations.config)
    return {"keychain_removed": keychain_removed, "env_cleaned": env_cleaned}


def service_status(locations):
    saved = metadata(locations)
    port = saved.get("port", DEFAULT_PORT)
    status = health(port, token=read_auth_token(locations.data))
    loaded = is_loaded(locations)
    healthy = bool(
        loaded
        and status
        and status.get("application") == "axiom"
        and status.get("data_dir") == str(locations.data)
    )
    return {
        "installed": locations.agent.is_file(),
        "loaded": loaded,
        "healthy": healthy,
        "pid": status.get("pid") if healthy else None,
        "url": f"http://127.0.0.1:{port}",
        "data_dir": str(locations.data),
        "config": str(locations.config),
        "logs": str(locations.logs),
        "release": saved.get("release"),
        "counts": workspace_counts(locations.data)
        if (locations.data / "knowledge.sqlite").is_file()
        else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "plan",
            "install",
            "status",
            "start",
            "stop",
            "restart",
            "logs",
            "prune",
            "uninstall",
            "token",
            "rotate-token",
            "set-api-key",
            "migrate-api-key",
            "clear-api-key",
        ],
    )
    parser.add_argument("--source", type=Path, default=SOURCE_ROOT)
    parser.add_argument("--source-data", type=Path)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--takeover-existing", action="store_true")
    parser.add_argument("--with-auth", action="store_true")
    parser.add_argument("--write-plist", type=Path)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--keep-releases", type=int, default=KEEP_RELEASES)
    parser.add_argument("--keep-backups", type=int, default=KEEP_UPDATE_BACKUPS)
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        parser.error("This service manager requires macOS")
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    if args.keep_releases < 1:
        parser.error("--keep-releases must be at least 1")
    if args.keep_backups < 0:
        parser.error("--keep-backups must be non-negative")
    os.umask(0o077)
    locations = Locations(Path.home())
    try:
        if args.command == "plan":
            release = release_path(args.source, locations)
            if args.write_plist:
                args.write_plist.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(args.write_plist, plistlib.dumps(launch_agent(locations, release, args.port)))
            print(
                json.dumps(
                    {
                        "source_workspace": str(source_workspace(args.source, args.source_data)),
                        "data": str(locations.data),
                        "release": str(release),
                        "configuration": str(locations.config),
                        "launch_agent": str(locations.agent),
                        "logs": str(locations.logs),
                        "url": f"http://127.0.0.1:{args.port}",
                    },
                    indent=2,
                )
            )
        elif args.command == "install":
            install(
                args.source.resolve(),
                locations,
                port=args.port,
                explicit_data=args.source_data,
                takeover=args.takeover_existing,
            )
        elif args.command == "status":
            print(json.dumps(service_status(locations), indent=2))
        elif args.command in {"start", "restart"}:
            if not locations.agent.is_file():
                raise RuntimeError("Install the service first")
            saved = metadata(locations)
            port = saved.get("port", DEFAULT_PORT)
            previous = health(port, token=read_auth_token(locations.data))
            if args.command == "restart" and is_loaded(locations):
                # SIGTERM permits in-flight requests and SQLite transactions to finish.
                execute(["/bin/launchctl", "kill", "SIGTERM", locations.target])
            else:
                execute(["/bin/launchctl", "enable", locations.target])
                if not is_loaded(locations):
                    execute(["/bin/launchctl", "bootstrap", locations.domain, str(locations.agent)])
            wait_healthy(
                locations,
                port,
                previous_pid=previous.get("pid") if args.command == "restart" and previous else None,
            )
            payload = service_status(locations)
            if args.command == "start" and args.with_auth:
                auth_token = load_or_create_auth_token(locations.data)
                payload["launch_url"] = f"http://127.0.0.1:{port}/#axiom_token={auth_token}"
            print(json.dumps(payload, indent=2))
        elif args.command == "token":
            print(load_or_create_auth_token(locations.data))
        elif args.command == "rotate-token":
            rotate_auth_token(locations.data)
            restarted = False
            if is_loaded(locations) and locations.agent.is_file():
                saved = metadata(locations)
                port = saved.get("port", DEFAULT_PORT)
                previous = health(port, token=read_auth_token(locations.data))
                execute(["/bin/launchctl", "kill", "SIGTERM", locations.target])
                wait_healthy(locations, port, previous_pid=previous.get("pid") if previous else None)
                restarted = True
            print(json.dumps({"rotated": True, "restarted": restarted}, indent=2))
        elif args.command == "set-api-key":
            raw_key = (
                sys.stdin.read().strip()
                if not sys.stdin.isatty()
                else getpass.getpass("Enter AXIOM_MODEL_API_KEY: ").strip()
            )
            print(json.dumps(store_api_key(locations, raw_key), indent=2))
        elif args.command == "migrate-api-key":
            print(json.dumps(migrate_api_key(locations, source=args.source.resolve()), indent=2))
        elif args.command == "clear-api-key":
            print(json.dumps(clear_api_key(locations), indent=2))
        elif args.command in {"stop", "uninstall"}:
            execute(["/bin/launchctl", "disable", locations.target])
            if is_loaded(locations):
                execute(["/bin/launchctl", "bootout", locations.target])
            if args.command == "uninstall":
                if (
                    locations.agent.is_file()
                    and plistlib.loads(locations.agent.read_bytes()).get("Label") != SERVICE_LABEL
                ):
                    raise RuntimeError("Refusing to remove an unrecognized launch agent")
                locations.agent.unlink(missing_ok=True)
            print(
                "Service stopped and disabled. Research data, configuration, runtime releases, and logs were retained."
            )
        elif args.command == "logs":
            arguments = ["/usr/bin/tail", "-n", "80"]
            if args.follow:
                arguments.append("-F")
            arguments.extend(
                [str(locations.logs / "application.log"), str(locations.logs / "launchd.stderr.log")]
            )
            raise SystemExit(subprocess.call(arguments))  # noqa: S603
        elif args.command == "prune":
            with installer_lock(locations):
                active = active_release_path(locations)
                pruned_releases = prune_releases(locations, active, keep=args.keep_releases)
                pruned_backups = prune_update_backups(locations, keep=args.keep_backups)
            print(
                json.dumps(
                    {
                        "active_release": str(active),
                        "pruned_releases": {
                            "count": len(pruned_releases),
                            "names": sorted(path.name for path in pruned_releases),
                        },
                        "pruned_update_backups": {
                            "count": len(pruned_backups),
                            "names": sorted(path.name for path in pruned_backups),
                        },
                    },
                    indent=2,
                )
            )
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = (
            exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        )
        parser.exit(1, f"Axiom service: {detail}\n")


if __name__ == "__main__":
    main()
