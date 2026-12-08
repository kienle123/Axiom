"""CLI entrypoint for launching Axiom's local MCP stdio server."""

import argparse
import os
import sys
from pathlib import Path

from .client import AxiomApiClient
from .server import AxiomMcpServer
from .tools import ToolRegistry


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Axiom's local loopback-only MCP stdio server.")
    parser.add_argument(
        "--api-url",
        default=None,
        help="Loopback Axiom server URL (defaults to AXIOM_API_URL or http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Axiom data directory containing .auth_token (defaults to AXIOM_DATA_DIR or OS app data).",
    )
    parser.add_argument(
        "--readonly",
        action="store_true",
        help="Expose only read tools (also enabled when AXIOM_MCP_READONLY=1).",
    )
    args = parser.parse_args(argv)
    readonly = args.readonly or _env_flag("AXIOM_MCP_READONLY")

    try:
        client = AxiomApiClient(api_url=args.api_url, data_dir=args.data_dir)
    except ValueError as exc:
        print(f"Axiom MCP startup error: {exc}", file=sys.stderr)
        return 2

    try:
        registry = ToolRegistry(client, readonly=readonly)
        server = AxiomMcpServer(registry)
        server.serve_stdio()
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
