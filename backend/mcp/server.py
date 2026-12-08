"""Zero-dependency newline-delimited JSON-RPC 2.0 stdio transport for Axiom MCP."""

import json
import sys
from typing import Any, TextIO

from .tools import ToolRegistry

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "axiom", "version": "0.1.0"}


def _jsonrpc_result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _jsonrpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


class AxiomMcpServer:
    """Handles MCP lifecycle and tool dispatch over stdio JSON-RPC."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def handle_message(self, payload: Any) -> dict[str, Any] | None:
        if not isinstance(payload, dict):
            return _jsonrpc_error(None, -32600, "Invalid Request: expected a JSON object")

        has_id = "id" in payload
        msg_id = payload.get("id")
        if payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
            return _jsonrpc_error(msg_id, -32600, "Invalid Request") if has_id else None

        method = payload["method"]
        params = payload.get("params")

        if method == "initialize":
            client_version = params.get("protocolVersion") if isinstance(params, dict) else None
            chosen_version = (
                client_version
                if client_version in SUPPORTED_PROTOCOL_VERSIONS
                else SUPPORTED_PROTOCOL_VERSIONS[0]
            )
            return _jsonrpc_result(
                msg_id,
                {
                    "protocolVersion": chosen_version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "Local Axiom knowledge-graph server. Read nodes with axiom_list_nodes / "
                        "axiom_get_node before modifying them so expected_version stays current. "
                        "Original source statements and PDF passage anchors are immutable."
                    ),
                },
            )

        if method in ("notifications/initialized", "notifications/cancelled"):
            return None

        if method == "ping":
            return _jsonrpc_result(msg_id, {})

        if method == "tools/list":
            return _jsonrpc_result(msg_id, {"tools": self.registry.list_tools()})

        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _jsonrpc_error(msg_id, -32602, "Invalid params: 'name' is required")
            arguments = params.get("arguments")
            if arguments is not None and not isinstance(arguments, dict):
                return _jsonrpc_error(msg_id, -32602, "Invalid params: 'arguments' must be an object")
            result = self.registry.call_tool(params["name"], arguments)
            return _jsonrpc_result(msg_id, result)

        if not has_id:
            return None
        return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")

    def serve_stdio(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        in_stream = stdin if stdin is not None else sys.stdin
        out_stream = stdout if stdout is not None else sys.stdout
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                response = _jsonrpc_error(None, -32700, f"Parse error: {exc.msg}")
            else:
                response = self.handle_message(payload)
            if response is not None:
                out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
                out_stream.flush()
