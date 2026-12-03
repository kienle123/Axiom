"""Foreground entry point for both manual runs and launchd. No shell or Codex dependency."""

import argparse
import copy
import logging
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from .core.config import get_config as get_core_config
from .core.locations import PROJECT_ROOT, data_directory, environment_file
from .core.store import Store


@contextmanager
def workspace_lock(root: Path):
    """A workspace has one application owner, including across different TCP ports."""
    import fcntl

    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / ".server.lock").open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("This workspace is already open in another Axiom process") from exc
        try:
            handle.seek(0)
            handle.truncate()
            handle.write(str(os.getpid()))
            handle.flush()
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class RedactQueryStringFilter(logging.Filter):
    """Strip query parameters from Uvicorn access logs so search queries stay private."""

    def filter(self, record: logging.LogRecord) -> bool:
        if (
            isinstance(record.args, tuple)
            and len(record.args) >= 3
            and isinstance(record.args[2], str)
            and "?" in record.args[2]
        ):
            args = list(record.args)
            args[2] = args[2].split("?", 1)[0] + "?<redacted>"
            record.args = tuple(args)
        elif not record.args and isinstance(record.msg, str) and "?" in record.msg:
            record.msg = re.sub(r'(\s/\S*?)\?[^\s"]+', r"\1?<redacted>", record.msg)
        return True


def rotate_launchd_logs(
    directory: Path, *, max_bytes: int = 5 * 1024 * 1024, backup_count: int = 3
) -> list[str]:
    """Rotate oversized launchd stdout/stderr logs in place without breaking open file descriptors."""
    if directory.is_symlink() or not directory.is_dir() or backup_count < 1 or max_bytes < 1:
        return []
    rotated: list[str] = []
    for name in ("launchd.stdout.log", "launchd.stderr.log"):
        active = directory / name
        if active.is_symlink() or not active.is_file():
            continue
        active.chmod(0o600)
        if active.stat().st_size <= max_bytes:
            continue
        for index in range(backup_count - 1, 0, -1):
            src = directory / f"{name}.{index}"
            dst = directory / f"{name}.{index + 1}"
            if dst.is_symlink():
                dst.unlink(missing_ok=True)
            if src.exists() and not src.is_symlink() and src.is_file():
                src.replace(dst)
                dst.chmod(0o600)
        first_backup = directory / f"{name}.1"
        if first_backup.is_symlink():
            first_backup.unlink(missing_ok=True)
        out_fd = os.open(first_backup, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(out_fd, "wb") as dst_handle, active.open("rb") as src_handle:
            shutil.copyfileobj(src_handle, dst_handle, length=1024 * 1024)
        first_backup.chmod(0o600)
        # Truncate in place so launchd continues appending to the existing inode/fd cleanly.
        trunc_fd = os.open(active, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        os.close(trunc_fd)
        active.chmod(0o600)
        rotated.append(name)
    return rotated


def log_configuration(directory: Path):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"redact_query": {"()": "backend.run.RedactQueryStringFilter"}},
        "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
        "handlers": {
            "application": {
                "class": "logging.handlers.RotatingFileHandler",
                "formatter": "plain",
                "filename": str(directory / "application.log"),
                "maxBytes": 5 * 1024 * 1024,
                "backupCount": 5,
                "encoding": "utf-8",
            },
            "access": {
                "class": "logging.handlers.RotatingFileHandler",
                "formatter": "plain",
                "filters": ["redact_query"],
                "filename": str(directory / "access.log"),
                "maxBytes": 5 * 1024 * 1024,
                "backupCount": 3,
                "encoding": "utf-8",
            },
        },
        "root": {"handlers": ["application"], "level": "INFO"},
        "loggers": {
            "uvicorn": {"handlers": ["application"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"level": "INFO"},
            "uvicorn.access": {
                "handlers": ["access"],
                "filters": ["redact_query"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }


def console_log_configuration() -> dict:
    """Copy Uvicorn's default log configuration with query-string redaction applied."""
    config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    filters = config.setdefault("filters", {})
    filters["redact_query"] = {"()": "backend.run.RedactQueryStringFilter"}
    access_logger = config.get("loggers", {}).get("uvicorn.access")
    if isinstance(access_logger, dict):
        access_logger.setdefault("filters", []).append("redact_query")
    return config


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the local Axiom application")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--log-dir", type=Path)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)
    os.umask(0o077)
    env_file = environment_file(args.env_file)
    if env_file:
        if not env_file.is_file():
            parser.error(f"Configuration file not found: {env_file}")
        if not env_file.is_symlink():
            env_file.chmod(0o600)
        load_dotenv(env_file, override=False)
    root = data_directory(args.data_dir)
    # Never quietly create an empty workspace while legacy research remains behind.
    legacy = PROJECT_ROOT / "data" / "knowledge.sqlite"
    if (
        args.data_dir is None
        and not os.environ.get("AXIOM_DATA_DIR")
        and legacy.exists()
        and not (root / "knowledge.sqlite").exists()
    ):
        parser.error(
            "Existing research is still in ./data. Run scripts/macos/service.py install to migrate it, or explicitly set AXIOM_DATA_DIR to the legacy workspace."
        )
    os.environ["AXIOM_DATA_DIR"] = str(root)
    try:
        default_port = str(get_core_config().service.default_port)
        port = args.port if args.port is not None else int(os.getenv("AXIOM_PORT", default_port))
    except ValueError:
        parser.error("AXIOM_PORT must be an integer")
    if not 1 <= port <= 65535:
        parser.error("Port must be between 1 and 65535")
    if not (PROJECT_ROOT / "frontend" / "dist" / "index.html").is_file():
        parser.error("Frontend assets are missing. Run npm run build before starting Axiom.")
    try:
        with workspace_lock(root):
            store = Store(root)
            recovered = store.recover_interrupted_runs()
            if recovered:
                print(
                    f"Recorded {recovered} interrupted extraction run(s); no requests were retried.",
                    flush=True,
                )
            if args.log_dir:
                rotate_launchd_logs(args.log_dir)
                config = log_configuration(args.log_dir)
            else:
                config = console_log_configuration()
            # The lock remains held until Uvicorn has shut down fully.
            uvicorn.run(
                "backend.main:create_app",
                factory=True,
                host="127.0.0.1",
                port=port,
                log_config=config,
            )
    except RuntimeError as exc:
        parser.exit(1, f"Axiom could not start: {exc}\n")


if __name__ == "__main__":
    main()
