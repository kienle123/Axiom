# Linking Axiom via MCP (Antigravity, Gemini CLI, Claude, Claude Code, ChatGPT & Codex)

Axiom includes a lightweight, **loopback-only** [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) `stdio` server (`python -m backend.mcp`). Linking it gives an AI session direct, validated read/write access to your local Axiom knowledge graph (documents, passages, nodes, pending proposals, and edges) without touching raw SQLite or sending data to unauthorized endpoints.

## Client Compatibility at a Glance

| Client | Local `stdio` MCP | Config file or CLI command | Notes |
| --- | --- | --- | --- |
| **Antigravity** (App / IDE / `agy`) | Yes | `~/.gemini/config/mcp_config.json` | Standard local subprocess; zero interaction with Google/Antigravity auth |
| **Gemini CLI** | Yes | `~/.gemini/settings.json` (or `.gemini/settings.json`) | Verify with `/mcp list` |
| **Gemini web / mobile app** | No | — | Browser/mobile clients cannot spawn local `stdio` commands |
| **Claude Desktop** | Yes | `~/Library/Application Support/Claude/claude_desktop_config.json` | Restart Claude Desktop after saving |
| **Claude Code** | Yes | `claude mcp add ...` or `.mcp.json` | Verify with `claude mcp list` or `/mcp` |
| **OpenAI Codex CLI** | Yes | `codex mcp add ...` or `~/.codex/config.toml` | Verify with `codex mcp list` or `/mcp` |
| **ChatGPT web / desktop** | No (remote HTTPS only) | — | Requires remote HTTPS connectors; exposing local Axiom over public tunnels violates `SECURITY.md` |

## Prerequisites

1. **Axiom must be running locally** on `http://127.0.0.1:8000` (start `Axiom.app` or run `.venv/bin/python -m backend.run`).
2. **Replace `<path-to-axiom>`** in the snippets below with the absolute path to your local Axiom clone (and avoid trailing slashes).
3. **No tokens need to be hardcoded:** by default, `backend.mcp` automatically reads `.auth_token` from Axiom's data directory (`~/Library/Application Support/Axiom/data/.auth_token` on macOS). If your workspace is in a custom location, add `"AXIOM_DATA_DIR": "<path-to-data>"` under `env`.
4. **Optional read-only mode:** add `"AXIOM_MCP_READONLY": "1"` under `env` (or append `"--readonly"` to `args`) if you only want the assistant to inspect your graph without editing nodes or edges.

---

## 1. Antigravity

Edit `~/.gemini/config/mcp_config.json`:

```json
{
  "mcpServers": {
    "axiom": {
      "command": "<path-to-axiom>/.venv/bin/python",
      "args": ["-m", "backend.mcp"],
      "env": {
        "PYTHONPATH": "<path-to-axiom>"
      }
    }
  }
}
```

- **Verify in UI:** Open **Additional Options (...) → MCP Servers** and confirm `axiom` is listed with its 11 tools (5 read-only when `AXIOM_MCP_READONLY=1`).
- **Account safety:** `python -m backend.mcp` runs strictly as a local child process communicating over stdin/stdout with Antigravity and loopback HTTP (`127.0.0.1`) with Axiom. It never touches Antigravity auth, Google tokens, or remote endpoints.

---

## 2. Gemini CLI *(and Gemini web note)*

Add `mcpServers` to `~/.gemini/settings.json` (global) or `<project>/.gemini/settings.json` (project-scoped):

```json
{
  "mcpServers": {
    "axiom": {
      "command": "<path-to-axiom>/.venv/bin/python",
      "args": ["-m", "backend.mcp"],
      "env": {
        "PYTHONPATH": "<path-to-axiom>"
      }
    }
  }
}
```

Restart Gemini CLI and verify with:

```text
/mcp list
```

> [!NOTE]
> **Gemini web/mobile** runs strictly in Google's cloud UI and cannot launch local `stdio` binaries on your computer, so use **Gemini CLI** or **Antigravity** to connect to local Axiom.

---

## 3. Claude Desktop

Open (or create) the Claude Desktop config file:
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

Add the `axiom` server using full paths (GUI apps on macOS do not inherit shell `PATH` or virtualenvs):

```json
{
  "mcpServers": {
    "axiom": {
      "command": "<path-to-axiom>/.venv/bin/python",
      "args": ["-m", "backend.mcp"],
      "env": {
        "PYTHONPATH": "<path-to-axiom>"
      }
    }
  }
}
```

Quit and reopen Claude Desktop completely, then open the search/tools menu in a chat to confirm the `axiom_*` tools appear. *(If you have a custom workspace location, also add `"AXIOM_DATA_DIR": "<path-to-data>"` inside `"env"`.)*

---

## 4. Claude Code

Register Axiom directly via the Claude Code CLI:

```sh
claude mcp add --transport stdio axiom \
  -e PYTHONPATH=<path-to-axiom> \
  -- <path-to-axiom>/.venv/bin/python -m backend.mcp
```

Or check a shared `.mcp.json` into a workspace (with each user pointing to their own clone, or using Claude Code's `-s user` scope via `claude mcp add -s user ...`):

```json
{
  "mcpServers": {
    "axiom": {
      "command": "<path-to-axiom>/.venv/bin/python",
      "args": ["-m", "backend.mcp"],
      "env": {
        "PYTHONPATH": "<path-to-axiom>"
      }
    }
  }
}
```

Verify from your terminal or inside a Claude Code session:

```sh
claude mcp list
```

or inside Claude Code:

```text
/mcp
```

---

## 5. ChatGPT & OpenAI Codex CLI

### ChatGPT web / desktop

ChatGPT's MCP support (Developer Mode custom connectors) connects only to **remote `HTTPS`** MCP endpoints (`https://.../mcp`), **not** local `stdio` processes on `127.0.0.1`. Because Axiom is a single-user loopback-only app (see [SECURITY.md](../SECURITY.md)), **do not** expose Axiom's local API or an unauthenticated bridge over a public `ngrok` or tunnel URL to connect it from ChatGPT's cloud.

### OpenAI Codex CLI *(local `stdio`, supported)*

If you use OpenAI's local **Codex CLI**, link Axiom via:

```sh
codex mcp add axiom \
  --env PYTHONPATH=<path-to-axiom> \
  -- <path-to-axiom>/.venv/bin/python -m backend.mcp
```

Or add this table manually to `~/.codex/config.toml`:

```toml
[mcp_servers.axiom]
command = "<path-to-axiom>/.venv/bin/python"
args = ["-m", "backend.mcp"]
env = { PYTHONPATH = "<path-to-axiom>" }
```

Verify with `codex mcp list` or `/mcp` inside a Codex session.

---

## Security & Invariants

- **Zero new dependencies:** Uses Python stdlib plus Axiom's existing `httpx` and `pydantic` packages (`requirements.lock` unchanged).
- **Loopback-only HTTP:** `AXIOM_API_URL` rejects non-`http://` schemes, non-loopback hosts, embedded credentials, queries, and fragments, and sets `trust_env=False` and `follow_redirects=False` on the HTTP client.
- **Server-side validation preserved:** Every write flows through Axiom's FastAPI API (`POST /api/nodes`, `PATCH /api/nodes/{id}`, `POST /api/proposals/{id}/review`, `POST /api/edges`, etc.), enforcing Pydantic validation, immutable `original_statement` and PDF `anchors`, optimistic concurrency (`expected_version`), and `[MCP]`-tagged revision history.

## Environment Variables & Flags

| Variable / Flag | Default | Purpose |
| --- | --- | --- |
| `AXIOM_API_URL` / `--api-url` | `http://127.0.0.1:8000` | Loopback HTTP URL of the running Axiom service |
| `AXIOM_DATA_DIR` / `--data-dir` | OS Axiom data directory | Directory containing `.auth_token` |
| `AXIOM_AUTH_TOKEN` | Read from `.auth_token` | Explicit bearer header override (minimum 16 chars) |
| `AXIOM_MCP_READONLY` / `--readonly` | Off | Hide and block all mutating tools |

## Available Tools

### Read-only tools
| Tool | Purpose |
| --- | --- |
| `axiom_health` | Check local server reachability, schema version, data directory, and model status |
| `axiom_list_documents` | List ingested papers with page counts and reviewed/pending counts |
| `axiom_list_nodes` | Search or list active nodes and pending proposals with `version` and `graph_version` |
| `axiom_get_node` | Fetch full node details, incident edges, versions, and optional revision history |
| `axiom_get_passages` | Read parsed PDF passages by `passage_ids`, `page`, or search query `q` |

### Mutating tools *(omitted when `--readonly` or `AXIOM_MCP_READONLY=1`)*
| Tool | Purpose |
| --- | --- |
| `axiom_update_node` | Partially update mutable knowledge fields (`statement`, `latex`, `conditions`, `assumptions`, `notes`, etc.) and/or presentation (`name`, `summary`, `collapsed`) with optimistic concurrency and `[MCP]` audit note |
| `axiom_create_node` | Create a new manual scientific knowledge node |
| `axiom_review_proposal` | Accept or reject a pending node or edge proposal (with optional edits on node accept) |
| `axiom_create_edge` | Create a typed directed relationship between two nodes in the same paper |
| `axiom_update_edge` | Update endpoints, relationship type, or rationale on an existing edge |
| `axiom_delete_or_restore_item` | Soft-delete (archive) or restore a node or edge |

## Troubleshooting

- **`Cannot reach Axiom server at http://127.0.0.1:8000`:** Start `Axiom.app` or `.venv/bin/python -m backend.run` first.
- **HTTP 401 authentication failure:** Ensure `AXIOM_DATA_DIR` matches the data directory of your running Axiom instance so the MCP server reads the matching `.auth_token`.
- **HTTP 409 version conflict:** Another edit (e.g., in the browser UI) incremented the node or edge version. Re-run `axiom_get_node` to fetch the latest `version` / `graph_version` and retry.
- **Process closes or `ModuleNotFoundError: No module named 'backend'`:** Confirm `"PYTHONPATH": "<path-to-axiom>"` is set in `env` and `"command"` points to `<path-to-axiom>/.venv/bin/python`.
