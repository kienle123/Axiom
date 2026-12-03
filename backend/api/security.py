"""HTTP security middleware, session authentication routes, and health status."""

import hashlib
import math
import os
import secrets
import threading
import time
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from ..core.auth import (
    BOOTSTRAP_CODE_TTL_SECONDS,
    CSRF_COOKIE_NAME,
    CSRF_HEADER,
    DEFAULT_SESSION_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    extract_header_token,
    issue_session_cookies,
    load_or_create_auth_token,
    parse_session_expiry,
    verify_auth_token,
    verify_csrf_token,
    verify_session_cookie,
)
from ..core.models import SCHEMA_VERSION, StrictModel
from ..core.secrets import model_api_key_source
from ..core.store import DATABASE_VERSION
from ..extraction.providers import public_endpoint

_MAX_NON_MULTIPART_BODY = 2 * 1024 * 1024
_MAX_MULTIPART_UPLOAD_BODY = 26 * 1024 * 1024
_LOGIN_RATE_LIMIT_MAX_FAILURES = 5
_LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60
_BODY_CHECKED_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_AUTH_EXEMPT_PATHS = frozenset({"/api/auth/status", "/api/auth/session"})


class SessionLoginRequest(StrictModel):
    token: str = Field(min_length=1, max_length=512)


def _body_limit_for_request(request: Request) -> int | None:
    if request.method not in _BODY_CHECKED_METHODS:
        return None
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if (
        request.method == "POST"
        and request.url.path == "/api/documents"
        and content_type == "multipart/form-data"
    ):
        return _MAX_MULTIPART_UPLOAD_BODY
    return _MAX_NON_MULTIPART_BODY


def _hash_code(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def register_security(app, store, *, test_host_allowed: bool, auth_required: bool) -> str:
    """Attach HTTP security headers, CSRF/session checks, auth endpoints, and /api/health."""
    auth_token = load_or_create_auth_token(store.root)
    app.state.auth_token = auth_token
    app.state.auth_required = auth_required
    auth_lock = threading.Lock()
    revoked_sessions: dict[str, int] = {}
    bootstrap_codes: dict[str, int] = {}
    login_failures: list[float] = []

    def _active_revoked_ids(now_epoch: int) -> frozenset[str]:
        with auth_lock:
            expired = [sid for sid, exp in revoked_sessions.items() if exp <= now_epoch]
            for sid in expired:
                revoked_sessions.pop(sid, None)
            return frozenset(revoked_sessions)

    def _revoke_session_cookie(cookie_value: str | None) -> None:
        now_epoch = int(time.time())
        active_revoked = _active_revoked_ids(now_epoch)
        session_id = verify_session_cookie(
            auth_token, cookie_value, revoked_sessions=active_revoked, now=now_epoch
        )
        if session_id is None:
            return
        expires_at = parse_session_expiry(cookie_value) or (now_epoch + DEFAULT_SESSION_TTL_SECONDS)
        with auth_lock:
            revoked_sessions[session_id] = expires_at

    def _issue_bootstrap_code() -> str:
        raw_code = secrets.token_urlsafe(24)
        now_epoch = int(time.time())
        digest = _hash_code(raw_code)
        with auth_lock:
            expired = [key for key, exp in bootstrap_codes.items() if exp <= now_epoch]
            for key in expired:
                bootstrap_codes.pop(key, None)
            bootstrap_codes[digest] = now_epoch + BOOTSTRAP_CODE_TTL_SECONDS
        return raw_code

    def _consume_bootstrap_code(candidate: str) -> bool:
        if not candidate:
            return False
        now_epoch = int(time.time())
        digest = _hash_code(candidate)
        with auth_lock:
            expired = [key for key, exp in bootstrap_codes.items() if exp <= now_epoch]
            for key in expired:
                bootstrap_codes.pop(key, None)
            expires_at = bootstrap_codes.pop(digest, None)
        return expires_at is not None and expires_at > now_epoch

    def apply_security_headers(response: Response) -> Response:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response.headers.setdefault("Content-Security-Policy", _APP_CSP)
        return response

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Loopback binding plus Host/Origin/Fetch-Metadata and local session token checks guard the API.
        host = request.url.hostname
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        if test_host_allowed:
            allowed_hosts.add("testserver")
        if host not in allowed_hosts:
            return apply_security_headers(
                JSONResponse({"detail": "This app only serves local hosts"}, status_code=403)
            )
        if request.url.path.startswith("/api/"):
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
                return apply_security_headers(
                    JSONResponse({"detail": "Cross-site requests are disabled"}, status_code=403)
                )
        has_valid_header = verify_auth_token(extract_header_token(request.headers), auth_token)
        origin = request.headers.get("origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme != request.url.scheme or parsed.netloc != request.headers.get("host"):
                return apply_security_headers(
                    JSONResponse({"detail": "Cross-origin requests are disabled"}, status_code=403)
                )
        elif (
            not test_host_allowed
            and not has_valid_header
            and request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and request.url.path.startswith("/api/")
        ):
            return apply_security_headers(JSONResponse({"detail": "Missing Origin header"}, status_code=403))

        if (
            auth_required
            and request.url.path.startswith("/api/")
            and request.url.path not in _AUTH_EXEMPT_PATHS
            and not has_valid_header
        ):
            now_epoch = int(time.time())
            session_id = verify_session_cookie(
                auth_token,
                request.cookies.get(SESSION_COOKIE_NAME),
                revoked_sessions=_active_revoked_ids(now_epoch),
                now=now_epoch,
            )
            if session_id is None:
                return apply_security_headers(
                    JSONResponse(
                        {"detail": "Authentication required"},
                        status_code=401,
                        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
                    )
                )
            if request.method in _BODY_CHECKED_METHODS and not verify_csrf_token(
                auth_token, session_id, request.headers.get(CSRF_HEADER)
            ):
                return apply_security_headers(
                    JSONResponse(
                        {"detail": "Invalid or missing CSRF token"},
                        status_code=403,
                        headers={"Cache-Control": "no-store"},
                    )
                )

        body_limit = _body_limit_for_request(request)
        if body_limit is not None:
            limit_mb = body_limit // (1024 * 1024)
            raw_len = request.headers.get("content-length")
            if raw_len:
                try:
                    if int(raw_len) > body_limit:
                        return apply_security_headers(
                            JSONResponse(
                                {"detail": f"Request body exceeds {limit_mb} MB limit"}, status_code=413
                            )
                        )
                except ValueError:
                    return apply_security_headers(
                        JSONResponse({"detail": "Invalid Content-Length header"}, status_code=400)
                    )
            total_bytes = 0
            chunks: list[bytes] = []
            async for chunk in request.stream():
                total_bytes += len(chunk)
                if total_bytes > body_limit:
                    return apply_security_headers(
                        JSONResponse({"detail": f"Request body exceeds {limit_mb} MB limit"}, status_code=413)
                    )
                chunks.append(chunk)
            request._body = b"".join(chunks)

        response = await call_next(request)
        return apply_security_headers(response)

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        has_valid_header = verify_auth_token(extract_header_token(request.headers), auth_token)
        now_epoch = int(time.time())
        authenticated = (
            (not auth_required)
            or has_valid_header
            or (
                verify_session_cookie(
                    auth_token,
                    request.cookies.get(SESSION_COOKIE_NAME),
                    revoked_sessions=_active_revoked_ids(now_epoch),
                    now=now_epoch,
                )
                is not None
            )
        )
        return JSONResponse(
            {"auth_required": auth_required, "authenticated": authenticated},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/auth/bootstrap")
    def create_bootstrap_code(request: Request):
        if auth_required and not verify_auth_token(extract_header_token(request.headers), auth_token):
            raise HTTPException(403, "Bootstrap code requires master token header")
        return JSONResponse(
            {"code": _issue_bootstrap_code(), "expires_in": BOOTSTRAP_CODE_TTL_SECONDS},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/auth/session")
    def create_session(body: SessionLoginRequest):
        now_monotonic = time.monotonic()
        with auth_lock:
            cutoff = now_monotonic - _LOGIN_RATE_LIMIT_WINDOW_SECONDS
            login_failures[:] = [ts for ts in login_failures if ts > cutoff]
            if len(login_failures) >= _LOGIN_RATE_LIMIT_MAX_FAILURES:
                retry_after = max(
                    1, int(math.ceil(login_failures[0] + _LOGIN_RATE_LIMIT_WINDOW_SECONDS - now_monotonic))
                )
                return JSONResponse(
                    {"detail": "Too many failed login attempts"},
                    status_code=429,
                    headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
                )
        candidate = body.token.strip()
        if not (verify_auth_token(candidate, auth_token) or _consume_bootstrap_code(candidate)):
            with auth_lock:
                login_failures.append(now_monotonic)
            raise HTTPException(
                status_code=401, detail="Invalid session token", headers={"Cache-Control": "no-store"}
            )
        with auth_lock:
            login_failures.clear()
        session_value, csrf_value = issue_session_cookies(auth_token)
        response = JSONResponse({"authenticated": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            SESSION_COOKIE_NAME,
            session_value,
            httponly=True,
            samesite="strict",
            path="/",
            max_age=DEFAULT_SESSION_TTL_SECONDS,
        )
        response.set_cookie(
            CSRF_COOKIE_NAME,
            csrf_value,
            httponly=False,
            samesite="strict",
            path="/",
            max_age=DEFAULT_SESSION_TTL_SECONDS,
        )
        return response

    @app.post("/api/auth/logout")
    def clear_session(request: Request):
        _revoke_session_cookie(request.cookies.get(SESSION_COOKIE_NAME))
        response = JSONResponse({"authenticated": False}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(SESSION_COOKIE_NAME, path="/", samesite="strict")
        response.delete_cookie(CSRF_COOKIE_NAME, path="/", samesite="strict")
        return response

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "schema_version": SCHEMA_VERSION,
            "database_schema_version": DATABASE_VERSION,
            "application": "axiom",
            "pid": os.getpid(),
            "data_dir": str(store.root),
            "auth_required": auth_required,
            "model_key_source": model_api_key_source(),
            "model_configured": bool(os.getenv("AXIOM_MODEL_BASE_URL") and os.getenv("AXIOM_MODEL")),
            "model": os.getenv("AXIOM_MODEL", ""),
            "endpoint": public_endpoint(),
        }

    return auth_token
