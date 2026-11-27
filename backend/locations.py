"""Stable user-owned locations, independent of the source checkout and current directory."""

import os
import sys
from pathlib import Path

APP_NAME = "Axiom"
SERVICE_LABEL = "local.axiom.research"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def application_support() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "axiom"


def data_directory(explicit: Path | None = None) -> Path:
    configured = explicit if explicit is not None else os.environ.get("AXIOM_DATA_DIR")
    return Path(configured or application_support() / "data").expanduser().resolve()


def environment_file(explicit: Path | None = None) -> Path | None:
    configured = explicit if explicit is not None else os.environ.get("AXIOM_ENV_FILE")
    if configured:
        return Path(configured).expanduser().resolve()
    installed = application_support() / "config" / ".env"
    if installed.is_file():
        return installed
    source = PROJECT_ROOT / ".env"
    return source if source.is_file() else None
