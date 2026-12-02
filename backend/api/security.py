"""HTTP security middleware, session authentication routes, and health status."""

import os
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from ..core.auth import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER,
    SESSION_COOKIE_NAME,
    extract_header_token,
    issue_session_cookies,
    load_or_create_auth_token,
    verify_auth_token,
    verify_csrf_token,
    verify_session_cookie,
)
from ..core.models import SCHEMA_VERSION, StrictModel
from ..core.secrets import model_api_key_source
from ..core.store import DATABASE_VERSION
from ..extraction.providers import public_endpoint

_MAX_NON_MULTIPART_BODY = 2 * 1024 * 1024
_APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_AUTH_EXEMPT_PATHS = frozenset({"/api/auth/status", "/api/auth/session", "/api/auth/logout"})


class SessionLoginRequest(StrictModel):
    token: str = Field(min_length=1, max_length=512)


def register_security(app, store, *, test_host_allowed: bool, auth_required: bool) -> str:
    """Attach HTTP security headers, CSRF/session checks, auth endpoints, and /api/health."""
    auth_token = load_or_create_auth_token(store.root)
    app.state.auth_token = auth_token
    app.state.auth_required = auth_required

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
            session_id = verify_session_cookie(auth_token, request.cookies.get(SESSION_COOKIE_NAME))
            if session_id is None:
                return apply_security_headers(
                    JSONResponse(
                        {"detail": "Authentication required"},
                        status_code=401,
                        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
                    )
                )
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not verify_csrf_token(
                auth_token, session_id, request.headers.get(CSRF_HEADER)
            ):
                return apply_security_headers(
                    JSONResponse(
                        {"detail": "Invalid or missing CSRF token"},
                        status_code=403,
                        headers={"Cache-Control": "no-store"},
                    )
                )

        content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if request.method in {"POST", "PUT", "PATCH"} and content_type != "multipart/form-data":
            raw_len = request.headers.get("content-length")
            if raw_len:
                try:
                    if int(raw_len) > _MAX_NON_MULTIPART_BODY:
                        return apply_security_headers(
                            JSONResponse({"detail": "Request body exceeds 2 MB limit"}, status_code=413)
                        )
                except ValueError:
                    return apply_security_headers(
                        JSONResponse({"detail": "Invalid Content-Length header"}, status_code=400)
                    )
            body = await request.body()
            if len(body) > _MAX_NON_MULTIPART_BODY:
                return apply_security_headers(
                    JSONResponse({"detail": "Request body exceeds 2 MB limit"}, status_code=413)
                )

        response = await call_next(request)
        return apply_security_headers(response)

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        has_valid_header = verify_auth_token(extract_header_token(request.headers), auth_token)
        authenticated = (
            (not auth_required)
            or has_valid_header
            or (verify_session_cookie(auth_token, request.cookies.get(SESSION_COOKIE_NAME)) is not None)
        )
        return JSONResponse(
            {"auth_required": auth_required, "authenticated": authenticated},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/auth/session")
    def create_session(body: SessionLoginRequest):
        if not verify_auth_token(body.token.strip(), auth_token):
            raise HTTPException(401, "Invalid session token")
        session_value, csrf_value = issue_session_cookies(auth_token)
        response = JSONResponse({"authenticated": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(SESSION_COOKIE_NAME, session_value, httponly=True, samesite="strict", path="/")
        response.set_cookie(CSRF_COOKIE_NAME, csrf_value, httponly=False, samesite="strict", path="/")
        return response

    @app.post("/api/auth/logout")
    def clear_session():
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
