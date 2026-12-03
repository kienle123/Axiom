"""Local session token authentication and HMAC-bound browser cookies."""

import hashlib
import hmac
import os
import secrets
import tempfile
import time
from collections.abc import Collection, Mapping
from pathlib import Path

AUTH_FILE_NAME = ".auth_token"
SESSION_COOKIE_NAME = "axiom_session"
CSRF_COOKIE_NAME = "axiom_csrf"
AUTH_HEADER = "x-axiom-token"
CSRF_HEADER = "x-axiom-csrf"
_MIN_TOKEN_LENGTH = 16
DEFAULT_SESSION_TTL_SECONDS = 24 * 60 * 60
BOOTSTRAP_CODE_TTL_SECONDS = 60


def _env_auth_value() -> str:
    value = os.getenv("AXIOM_AUTH_TOKEN", "").strip()
    if value and len(value) < _MIN_TOKEN_LENGTH:
        raise ValueError(f"AXIOM_AUTH_TOKEN must be at least {_MIN_TOKEN_LENGTH} characters")
    return value


def read_auth_token(root: Path) -> str | None:
    """Return the configured or persisted auth token without creating one."""
    env_value = _env_auth_value()
    if env_value:
        return env_value
    token_path = root / AUTH_FILE_NAME
    if token_path.is_symlink() or not token_path.is_file():
        return None
    try:
        value = token_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value if len(value) >= _MIN_TOKEN_LENGTH else None


def write_auth_token(root: Path, value: str) -> Path:
    """Atomically write the workspace auth token with owner-only permissions."""
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = root / AUTH_FILE_NAME
    if target.is_symlink():
        raise RuntimeError("Refusing to write symlinked auth token file")
    fd, temp_name = tempfile.mkstemp(dir=root, prefix=".auth-token-")
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{value}\n")
        temporary.chmod(0o600)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def load_or_create_auth_token(root: Path) -> str:
    """Return the active workspace auth token, generating one on first startup."""
    env_value = _env_auth_value()
    if env_value:
        return env_value
    token_path = root / AUTH_FILE_NAME
    if token_path.is_symlink():
        raise RuntimeError("Refusing a symlinked workspace auth token file")
    if token_path.is_file():
        token_path.chmod(0o600)
        existing = token_path.read_text(encoding="utf-8").strip()
        if len(existing) >= _MIN_TOKEN_LENGTH:
            return existing
    generated = secrets.token_urlsafe(32)
    write_auth_token(root, generated)
    return generated


def rotate_auth_token(root: Path) -> str:
    """Replace the persisted workspace auth token with a fresh random secret."""
    generated = secrets.token_urlsafe(32)
    write_auth_token(root, generated)
    return generated


def verify_auth_token(candidate: str | None, expected: str) -> bool:
    """Verify a presented bearer/header token using constant-time comparison."""
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate, expected)


def extract_header_token(headers: Mapping[str, str]) -> str | None:
    """Read a token from X-Axiom-Token or Authorization: Bearer headers."""
    direct = headers.get(AUTH_HEADER)
    if direct:
        stripped = direct.strip()
        if stripped:
            return stripped
    auth = headers.get("authorization")
    if auth and len(auth) > 7 and auth[:7].lower() == "bearer ":
        stripped = auth[7:].strip()
        if stripped:
            return stripped
    return None


def _hmac_hex(secret: str, message: str) -> str:
    return hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_session_cookies(
    master: str, *, ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS, now: int | None = None
) -> tuple[str, str]:
    """Create HMAC-bound, expiring (session_cookie, csrf_cookie) values."""
    session_id = secrets.token_urlsafe(24)
    issued_at = int(time.time()) if now is None else int(now)
    expires_at = issued_at + max(1, int(ttl_seconds))
    payload = f"{session_id}.{expires_at}"
    session_value = f"{payload}.{_hmac_hex(master, f'session:{payload}')}"
    csrf_value = _hmac_hex(master, f"csrf:{session_id}")
    return session_value, csrf_value


def parse_session_expiry(cookie_value: str | None) -> int | None:
    """Extract the signed expiration epoch timestamp from a session cookie string."""
    if not cookie_value:
        return None
    parts = cookie_value.split(".")
    if len(parts) != 3:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def verify_session_cookie(
    master: str,
    cookie_value: str | None,
    *,
    revoked_sessions: Mapping[str, int] | Collection[str] | None = None,
    now: int | None = None,
) -> str | None:
    """Validate the signed session cookie signature, TTL, and revocation state."""
    if not cookie_value or not master:
        return None
    parts = cookie_value.split(".")
    if len(parts) != 3:
        return None
    session_id, expires_raw, signature = parts
    if not session_id or not expires_raw or not signature:
        return None
    try:
        expires_at = int(expires_raw)
    except ValueError:
        return None
    payload = f"{session_id}.{expires_at}"
    expected = _hmac_hex(master, f"session:{payload}")
    if not hmac.compare_digest(signature, expected):
        return None
    current_time = int(time.time()) if now is None else int(now)
    if expires_at <= current_time:
        return None
    if revoked_sessions and session_id in revoked_sessions:
        return None
    return session_id


def verify_csrf_token(master: str, session_id: str, candidate: str | None) -> bool:
    """Validate the X-Axiom-CSRF header against the active authenticated session."""
    if not candidate or not master or not session_id:
        return False
    expected = _hmac_hex(master, f"csrf:{session_id}")
    return hmac.compare_digest(candidate, expected)
