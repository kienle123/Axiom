"""Keychain credential storage and .env migration helpers for macOS service."""

from pathlib import Path

from dotenv import dotenv_values, unset_key

from backend.core.secrets import KEYCHAIN_ACCOUNT, delete_keychain_secret, set_keychain_secret
from backend.workspace.backup_crypto import BACKUP_KEY_ACCOUNT, MIN_PASSPHRASE_LENGTH

from .releases import Locations


def enforce_private_env_permissions(config_path: Path) -> bool:
    """Enforce owner-only 0o600 permissions on a non-symlink .env file."""
    if config_path.is_symlink() or not config_path.is_file():
        return False
    config_path.chmod(0o600)
    return True


def strip_env_api_key(config_path: Path) -> bool:
    """Remove plaintext AXIOM_MODEL_API_KEY from an .env file while enforcing 0o600 permissions."""
    if config_path.is_symlink() or not config_path.is_file():
        return False
    enforce_private_env_permissions(config_path)
    if KEYCHAIN_ACCOUNT not in dotenv_values(config_path):
        return False
    unset_key(str(config_path), KEYCHAIN_ACCOUNT)
    enforce_private_env_permissions(config_path)
    return True


def store_api_key(locations: Locations, value: str) -> dict:
    """Store AXIOM_MODEL_API_KEY in macOS Keychain and strip any plaintext .env copy."""
    set_keychain_secret(value.strip(), KEYCHAIN_ACCOUNT)
    return {"stored": "keychain", "env_cleaned": strip_env_api_key(locations.config)}


def migrate_api_key(locations: Locations, *, source: Path | None = None, clean_source: bool = False) -> dict:
    """Move AXIOM_MODEL_API_KEY from installed/source .env into macOS Keychain."""
    source_env = (source / ".env") if source is not None else None
    candidates = [locations.config]
    if source_env is not None:
        candidates.append(source_env)
    value = ""
    for candidate in candidates:
        if not candidate.is_symlink() and candidate.is_file():
            enforce_private_env_permissions(candidate)
            found = (dotenv_values(candidate).get(KEYCHAIN_ACCOUNT) or "").strip()
            if found and not value:
                value = found
    if not value:
        raise RuntimeError("No AXIOM_MODEL_API_KEY found in configuration .env files")
    set_keychain_secret(value, KEYCHAIN_ACCOUNT)
    env_cleaned = strip_env_api_key(locations.config)
    source_env_cleaned = False
    source_has_key = False
    if source_env is not None and not source_env.is_symlink() and source_env.is_file():
        same_target = locations.config.exists() and source_env.resolve() == locations.config.resolve()
        if same_target:
            source_env_cleaned = env_cleaned
        else:
            enforce_private_env_permissions(source_env)
            source_has_key = KEYCHAIN_ACCOUNT in dotenv_values(source_env)
            if clean_source and source_has_key:
                source_env_cleaned = strip_env_api_key(source_env)
    result: dict[str, object] = {
        "migrated": True,
        "stored": "keychain",
        "env_cleaned": env_cleaned,
        "source_env_cleaned": source_env_cleaned,
    }
    if source_env is not None and source_has_key and not source_env_cleaned:
        result["warning"] = (
            f"Plaintext {KEYCHAIN_ACCOUNT} remains in {source_env}; "
            "re-run with --clean-source-env to remove it."
        )
    return result


def clear_api_key(locations: Locations) -> dict:
    """Delete AXIOM_MODEL_API_KEY from macOS Keychain and configuration .env."""
    keychain_removed = delete_keychain_secret(KEYCHAIN_ACCOUNT)
    env_cleaned = strip_env_api_key(locations.config)
    return {"keychain_removed": keychain_removed, "env_cleaned": env_cleaned}


def store_backup_key(value: str) -> dict:
    """Store AXIOM_BACKUP_KEY in macOS Keychain after enforcing minimum passphrase length."""
    cleaned = value.strip()
    if len(cleaned) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(f"Backup key must be at least {MIN_PASSPHRASE_LENGTH} characters")
    set_keychain_secret(cleaned, BACKUP_KEY_ACCOUNT)
    return {"stored": "keychain", "account": BACKUP_KEY_ACCOUNT}
