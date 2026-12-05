"""Client-side authenticated encryption (AES-256-CBC + HMAC-SHA256) for Google Drive backups."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..core.secrets import get_keychain_secret, keychain_supported, set_keychain_secret

ENCRYPTION_MAGIC = b"AXENC1\x00\x01"
ENCRYPTION_LABEL = "AXENC1-AES256-CBC-HMAC-SHA256"
SALT_BYTES = 32
MAC_BYTES = 32
PBKDF2_ITERATIONS = 200_000
MIN_PASSPHRASE_LENGTH = 12
BACKUP_KEY_ACCOUNT = "AXIOM_BACKUP_KEY"
BACKUP_KEY_FILE = ".backup_key"
OPENSSL_BIN = "/usr/bin/openssl"
_CHUNK_BYTES = 1024 * 1024


def _derive_keys(secret: str, salt: bytes) -> tuple[str, bytes]:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
        dklen=32,
    )
    enc_pass = hmac.new(dk, b"axiom-backup-enc-v1", hashlib.sha256).hexdigest()
    mac_key = hmac.new(dk, b"axiom-backup-mac-v1", hashlib.sha256).digest()
    return enc_pass, mac_key


def _resolve_openssl_bin() -> str:
    if Path(OPENSSL_BIN).is_file():
        return OPENSSL_BIN
    found = shutil.which("openssl")
    if found and Path(found).is_file():
        return found
    raise RuntimeError("System OpenSSL binary is unavailable")


def _run_openssl(args: list[str], enc_pass: str) -> None:
    openssl_bin = _resolve_openssl_bin()
    r_fd, w_fd = os.pipe()
    try:
        os.write(w_fd, (enc_pass + "\n").encode("ascii"))
    finally:
        os.close(w_fd)
    try:
        proc = subprocess.run(  # noqa: S603
            [openssl_bin, *args, "-pass", f"fd:{r_fd}"],
            pass_fds=(r_fd,),
            capture_output=True,
            check=False,
        )
    finally:
        os.close(r_fd)
    if proc.returncode != 0:
        raise ValueError("Backup encryption command failed")


def is_encrypted_backup(path: Path) -> bool:
    """Return True when the archive begins with Axiom's encrypted backup magic header."""
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            return handle.read(len(ENCRYPTION_MAGIC)) == ENCRYPTION_MAGIC
    except OSError:
        return False


def encrypt_file(source: Path, destination: Path, key: str) -> None:
    """Encrypt a verified backup ZIP using AES-256-CBC plus encrypt-then-MAC HMAC-SHA256."""
    secret = key.strip()
    if len(secret) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(f"Backup encryption key must be at least {MIN_PASSPHRASE_LENGTH} characters")
    salt = secrets.token_bytes(SALT_BYTES)
    enc_pass, mac_key = _derive_keys(secret, salt)
    with tempfile.TemporaryDirectory(prefix=".axiom-enc-") as temporary:
        ct_path = Path(temporary) / "payload.enc"
        _run_openssl(
            [
                "enc",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "1",
                "-md",
                "sha256",
                "-salt",
                "-in",
                str(source),
                "-out",
                str(ct_path),
            ],
            enc_pass,
        )
        mac = hmac.new(mac_key, ENCRYPTION_MAGIC + salt, hashlib.sha256)
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as out_handle:
                out_handle.write(ENCRYPTION_MAGIC)
                out_handle.write(salt)
                with ct_path.open("rb") as ct_handle:
                    while True:
                        block = ct_handle.read(_CHUNK_BYTES)
                        if not block:
                            break
                        mac.update(block)
                        out_handle.write(block)
                out_handle.write(mac.digest())
        finally:
            if destination.exists() and not destination.is_symlink():
                destination.chmod(0o600)


def decrypt_file(source: Path, destination: Path, key: str) -> None:
    """Authenticate an encrypted backup archive via HMAC-SHA256 before decrypting."""
    secret = key.strip()
    if len(secret) < MIN_PASSPHRASE_LENGTH:
        raise ValueError(f"Backup decryption key must be at least {MIN_PASSPHRASE_LENGTH} characters")
    if source.is_symlink() or not source.is_file():
        raise ValueError("Encrypted backup archive does not exist")
    total_size = source.stat().st_size
    header_size = len(ENCRYPTION_MAGIC) + SALT_BYTES
    if total_size <= header_size + MAC_BYTES:
        raise ValueError("Encrypted backup archive is truncated or corrupt")

    with source.open("rb") as src_handle:
        magic = src_handle.read(len(ENCRYPTION_MAGIC))
        if magic != ENCRYPTION_MAGIC:
            raise ValueError("Unsupported encrypted backup header")
        salt = src_handle.read(SALT_BYTES)
        enc_pass, mac_key = _derive_keys(secret, salt)
        ciphertext_bytes = total_size - header_size - MAC_BYTES
        mac = hmac.new(mac_key, magic + salt, hashlib.sha256)
        remaining = ciphertext_bytes
        while remaining > 0:
            chunk = src_handle.read(min(_CHUNK_BYTES, remaining))
            if not chunk:
                raise ValueError("Encrypted backup archive ended unexpectedly")
            mac.update(chunk)
            remaining -= len(chunk)
        expected_mac = src_handle.read(MAC_BYTES)
        if len(expected_mac) != MAC_BYTES or not hmac.compare_digest(mac.digest(), expected_mac):
            raise ValueError("Backup decryption failed: wrong key or tampered archive")

        with tempfile.TemporaryDirectory(prefix=".axiom-dec-") as temporary:
            ct_path = Path(temporary) / "payload.enc"
            out_path = Path(temporary) / "decrypted.zip"
            src_handle.seek(header_size)
            ct_fd = os.open(ct_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(ct_fd, "wb") as ct_handle:
                remaining = ciphertext_bytes
                while remaining > 0:
                    chunk = src_handle.read(min(_CHUNK_BYTES, remaining))
                    if not chunk:
                        raise ValueError("Encrypted backup archive ended unexpectedly")
                    ct_handle.write(chunk)
                    remaining -= len(chunk)
            _run_openssl(
                [
                    "enc",
                    "-d",
                    "-aes-256-cbc",
                    "-pbkdf2",
                    "-iter",
                    "1",
                    "-md",
                    "sha256",
                    "-salt",
                    "-in",
                    str(ct_path),
                    "-out",
                    str(out_path),
                ],
                enc_pass,
            )
            dst_fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(dst_fd, "wb") as dst_handle, out_path.open("rb") as dec_handle:
                shutil.copyfileobj(dec_handle, dst_handle, length=_CHUNK_BYTES)
    if destination.exists() and not destination.is_symlink():
        destination.chmod(0o600)


def _write_key_file(root: Path, key_value: str) -> None:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = root / BACKUP_KEY_FILE
    if target.is_symlink():
        raise RuntimeError("Refusing to write symlinked backup key file")
    fd, temp_name = tempfile.mkstemp(dir=root, prefix=".backup-key-")
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(key_value + "\n")
        temporary.chmod(0o600)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _read_key_file(root: Path | None) -> str | None:
    if root is None:
        return None
    key_path = root / BACKUP_KEY_FILE
    if key_path.is_symlink() or not key_path.is_file():
        return None
    key_path.chmod(0o600)
    value = key_path.read_text(encoding="utf-8").strip()
    return value if len(value) >= MIN_PASSPHRASE_LENGTH else None


def resolve_backup_key(
    root: Path | None = None,
    *,
    passphrase: str | None = None,
    create: bool = False,
) -> tuple[str, str]:
    """Resolve or provision the client-side backup encryption key and report its source."""
    if passphrase is not None:
        cleaned = passphrase.strip()
        if len(cleaned) < MIN_PASSPHRASE_LENGTH:
            raise ValueError(f"Backup passphrase must be at least {MIN_PASSPHRASE_LENGTH} characters")
        return cleaned, "passphrase"

    env_val = os.getenv(BACKUP_KEY_ACCOUNT, "").strip()
    if env_val:
        if len(env_val) < MIN_PASSPHRASE_LENGTH:
            raise ValueError(f"{BACKUP_KEY_ACCOUNT} must be at least {MIN_PASSPHRASE_LENGTH} characters")
        return env_val, "env"

    if "PYTEST_CURRENT_TEST" not in os.environ:
        kc_val = get_keychain_secret(BACKUP_KEY_ACCOUNT)
        if kc_val and len(kc_val.strip()) >= MIN_PASSPHRASE_LENGTH:
            return kc_val.strip(), "keychain"

    file_val = _read_key_file(root)
    if file_val:
        return file_val, "file"

    if not create:
        raise ValueError(
            "Backup encryption key not found; provide a passphrase, set AXIOM_BACKUP_KEY, "
            "or configure the workspace backup key."
        )

    generated = secrets.token_urlsafe(32)
    if "PYTEST_CURRENT_TEST" not in os.environ and keychain_supported():
        set_keychain_secret(generated, BACKUP_KEY_ACCOUNT)
        return generated, "keychain"
    if root is None:
        raise ValueError("Workspace root is required to store a generated backup encryption key")
    _write_key_file(root, generated)
    return generated, "file"


def backup_key_source(root: Path | None = None) -> str:
    """Report the configured backup encryption key location without revealing or generating it."""
    if os.getenv(BACKUP_KEY_ACCOUNT, "").strip():
        return "env"
    if "PYTEST_CURRENT_TEST" not in os.environ and get_keychain_secret(BACKUP_KEY_ACCOUNT):
        return "keychain"
    if _read_key_file(root):
        return "file"
    return "auto"
