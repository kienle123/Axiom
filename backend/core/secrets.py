"""macOS Keychain integration for storing private provider credentials safely."""

import os
import re
import subprocess
import sys
from pathlib import Path

from .locations import SERVICE_LABEL

SECURITY_BIN = "/usr/bin/security"
KEYCHAIN_SERVICE = SERVICE_LABEL
KEYCHAIN_ACCOUNT = "AXIOM_MODEL_API_KEY"
_IDENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def keychain_supported() -> bool:
    """Return True when macOS Keychain CLI is available."""
    return sys.platform == "darwin" and Path(SECURITY_BIN).is_file()


def _validate_ident(value: str, label: str) -> str:
    if not _IDENT_RE.fullmatch(value):
        raise ValueError(f"Invalid Keychain {label}")
    return value


def get_keychain_secret(account: str = KEYCHAIN_ACCOUNT, *, service: str = KEYCHAIN_SERVICE) -> str | None:
    """Read a secret from the user's macOS login Keychain without raising if absent."""
    if not keychain_supported():
        return None
    _validate_ident(account, "account")
    _validate_ident(service, "service")
    proc = subprocess.run(  # noqa: S603
        [SECURITY_BIN, "find-generic-password", "-s", service, "-a", account, "-w"],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    if proc.returncode != 0:
        return None
    value = proc.stdout.rstrip("\r\n")
    return value or None


def set_keychain_secret(
    value: str, account: str = KEYCHAIN_ACCOUNT, *, service: str = KEYCHAIN_SERVICE
) -> None:
    """Store or update a secret in macOS Keychain via hex stdin so secrets never appear in argv."""
    if not keychain_supported():
        raise RuntimeError("macOS Keychain is unavailable on this platform")
    if not value or not value.strip():
        raise ValueError("Secret value must not be empty")
    _validate_ident(account, "account")
    _validate_ident(service, "service")
    hex_value = value.encode("utf-8").hex()
    proc = subprocess.run(  # noqa: S603
        [SECURITY_BIN, "-i"],
        input=f"add-generic-password -U -s {service} -a {account} -X {hex_value}\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if proc.returncode != 0 or "security:" in proc.stderr.lower():
        raise RuntimeError("Could not store secret in macOS Keychain")


def delete_keychain_secret(account: str = KEYCHAIN_ACCOUNT, *, service: str = KEYCHAIN_SERVICE) -> bool:
    """Delete a stored secret from macOS Keychain if present."""
    if not keychain_supported():
        return False
    _validate_ident(account, "account")
    _validate_ident(service, "service")
    proc = subprocess.run(  # noqa: S603
        [SECURITY_BIN, "delete-generic-password", "-s", service, "-a", account],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    return proc.returncode == 0


def resolve_model_api_key() -> str:
    """Resolve AXIOM_MODEL_API_KEY from environment first, then macOS Keychain."""
    env_value = os.getenv("AXIOM_MODEL_API_KEY", "").strip()
    if env_value:
        return env_value
    if "PYTEST_CURRENT_TEST" not in os.environ:
        keychain_value = get_keychain_secret(KEYCHAIN_ACCOUNT)
        if keychain_value:
            return keychain_value
    return ""


def model_api_key_source() -> str:
    """Describe where AXIOM_MODEL_API_KEY is currently sourced from without exposing the value."""
    if os.getenv("AXIOM_MODEL_API_KEY", "").strip():
        return "env"
    if "PYTEST_CURRENT_TEST" not in os.environ and get_keychain_secret(KEYCHAIN_ACCOUNT):
        return "keychain"
    return "none"
