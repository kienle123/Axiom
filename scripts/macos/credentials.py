"""Keychain credential storage and .env migration helpers for macOS service."""

from pathlib import Path

from dotenv import dotenv_values, unset_key

from backend.core.secrets import KEYCHAIN_ACCOUNT, delete_keychain_secret, set_keychain_secret

from .releases import Locations


def strip_env_api_key(config_path: Path) -> bool:
    """Remove plaintext AXIOM_MODEL_API_KEY from an .env file while preserving 0o600 permissions."""
    if not config_path.is_file() or KEYCHAIN_ACCOUNT not in dotenv_values(config_path):
        return False
    unset_key(str(config_path), KEYCHAIN_ACCOUNT)
    config_path.chmod(0o600)
    return True


def store_api_key(locations: Locations, value: str) -> dict:
    """Store AXIOM_MODEL_API_KEY in macOS Keychain and strip any plaintext .env copy."""
    set_keychain_secret(value.strip(), KEYCHAIN_ACCOUNT)
    return {"stored": "keychain", "env_cleaned": strip_env_api_key(locations.config)}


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
    env_cleaned = strip_env_api_key(locations.config)
    return {"migrated": True, "stored": "keychain", "env_cleaned": env_cleaned}


def clear_api_key(locations: Locations) -> dict:
    """Delete AXIOM_MODEL_API_KEY from macOS Keychain and configuration .env."""
    keychain_removed = delete_keychain_secret(KEYCHAIN_ACCOUNT)
    env_cleaned = strip_env_api_key(locations.config)
    return {"keychain_removed": keychain_removed, "env_cleaned": env_cleaned}
