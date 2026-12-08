"""Loopback-only HTTP client for talking to Axiom's local FastAPI API."""

import ipaddress
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from ..core.auth import AUTH_HEADER, read_auth_token
from ..core.locations import data_directory

DEFAULT_API_URL = "http://127.0.0.1:8000"


class AxiomApiError(RuntimeError):
    """Raised when the local Axiom API rejects a request or is unreachable."""

    def __init__(self, detail: str, *, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _is_loopback_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    normalized = hostname.strip().lower().rstrip(".")
    if normalized == "localhost" or normalized.endswith(".localhost"):
        return True
    try:
        addr = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    return addr.is_loopback or bool(mapped and mapped.is_loopback)


def validate_loopback_api_url(raw_url: str) -> str:
    """Validate and normalize a local loopback HTTP base URL for Axiom."""
    candidate = raw_url.strip()
    if not candidate:
        raise ValueError("Axiom API URL cannot be empty")
    parsed = urlsplit(candidate)
    if parsed.scheme != "http":
        raise ValueError("Axiom MCP only supports local http:// loopback URLs")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Axiom API URL must not embed credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Axiom API URL must not include a query string or fragment")
    if not _is_loopback_host(parsed.hostname):
        raise ValueError("Axiom MCP refuses non-loopback API URLs; use 127.0.0.1, localhost, or ::1")
    path = parsed.path.rstrip("/")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return text[:400] if text else f"HTTP {response.status_code}"
    if isinstance(payload, dict) and "detail" in payload:
        detail = payload["detail"]
        if isinstance(detail, str):
            return detail
        return str(detail)
    return str(payload)[:400]


class AxiomApiClient:
    """Thin wrapper over Axiom's local REST API preserving all server-side invariants."""

    def __init__(
        self,
        *,
        api_url: str | None = None,
        data_dir: Path | None = None,
        token: str | None = None,
        timeout: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        resolved_url = api_url or os.getenv("AXIOM_API_URL") or DEFAULT_API_URL
        self.api_url = validate_loopback_api_url(resolved_url)
        self.data_dir = data_directory(data_dir)
        self._auth_value = token.strip() if token is not None else read_auth_token(self.data_dir)
        self._owns_client = http_client is None
        self._client = (
            http_client
            if http_client is not None
            else httpx.Client(
                base_url=self.api_url,
                timeout=timeout,
                trust_env=False,
                follow_redirects=False,
            )
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self) -> dict[str, str]:
        if not self._auth_value:
            return {}
        return {AUTH_HEADER: self._auth_value}

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        try:
            response = self._client.request(
                method,
                path,
                params=clean_params or None,
                json=json_body,
                headers=self._headers(),
            )
        except httpx.ConnectError as exc:
            raise AxiomApiError(
                f"Cannot reach Axiom server at {self.api_url}. Start the local Axiom app/service first."
            ) from exc
        except httpx.TimeoutException as exc:
            raise AxiomApiError(f"Axiom server at {self.api_url} timed out on {method} {path}.") from exc
        except httpx.HTTPError as exc:
            raise AxiomApiError(f"Local HTTP request to Axiom failed: {type(exc).__name__}") from exc

        if response.status_code == 401:
            raise AxiomApiError(
                f"Axiom rejected authentication (HTTP 401). Ensure AXIOM_DATA_DIR points to your Axiom data directory ({self.data_dir}) or set AXIOM_AUTH_TOKEN.",
                status_code=401,
            )
        if response.status_code == 409:
            detail = _extract_error_detail(response)
            raise AxiomApiError(
                f"Version conflict (HTTP 409): {detail} Fetch the latest node/edge with axiom_get_node and retry.",
                status_code=409,
            )
        if response.is_error:
            detail = _extract_error_detail(response)
            raise AxiomApiError(f"HTTP {response.status_code}: {detail}", status_code=response.status_code)

        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def health(self) -> dict[str, Any]:
        return self.request("GET", "/api/health")

    def list_documents(self) -> list[dict[str, Any]]:
        return self.request("GET", "/api/documents")

    def get_graph(self, *, document_id: str | None = None, q: str = "") -> dict[str, Any]:
        params: dict[str, Any] = {}
        if document_id is not None:
            params["document_id"] = document_id
        if q:
            params["q"] = q
        return self.request("GET", "/api/graph", params=params)

    def get_history(self, entity_id: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/api/history/{entity_id}")

    def get_passages(self, document_id: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/api/documents/{document_id}/passages")

    def create_node(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", "/api/nodes", json_body=body)

    def edit_node(self, node_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", f"/api/nodes/{node_id}", json_body=body)

    def edit_node_presentation(self, node_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", f"/api/graph/nodes/{node_id}/presentation", json_body=body)

    def review_proposal(self, proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", f"/api/proposals/{proposal_id}/review", json_body=body)

    def create_edge(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", "/api/edges", json_body=body)

    def edit_edge(self, edge_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", f"/api/edges/{edge_id}", json_body=body)

    def delete_item(self, kind: str, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        plural = "nodes" if kind == "node" else "edges"
        return self.request("DELETE", f"/api/graph/{plural}/{item_id}", json_body=body)

    def restore_item(self, kind: str, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", f"/api/graph/deleted/{kind}/{item_id}/restore", json_body=body)
