# Security Policy

## Deployment Warning

> [!WARNING]
> **Axiom is a single-user, loopback-only (`127.0.0.1`) local application.**
> Do **not** bind Axiom to `0.0.0.0`, expose it over a local area network (LAN), port-forward it, or place it behind a shared/public reverse proxy on the internet.

Axiom's authentication, session, CORS/Origin, and local-data model assumes that only the single local OS user running the service has access to `127.0.0.1`. Exposing it across a network removes that boundary and is explicitly unsupported.

## Supported Versions

Only the latest state of the `main` branch (and the current release build from `main`) receives security fixes:

| Version / Branch | Supported |
| --- | --- |
| `main` (latest) | Yes |
| Older commits / snapshots | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues, pull requests, or discussions.

Instead, report suspected vulnerabilities privately using **GitHub Private Vulnerability Reporting**:

- Open an advisory draft at: <https://github.com/kienle123/Axiom/security/advisories/new>

When reporting an issue, please include:
1. A clear description of the vulnerability and affected files or endpoints.
2. Step-by-step reproduction instructions or a minimal proof of concept.
3. Expected security boundary vs. observed behavior.

You can expect an acknowledgment within 5 business days and a coordinated remediation plan once the issue is reproduced.

## Threat Model & Built-In Controls

Axiom is designed to protect a local researcher's library, knowledge graphs, and API credentials against untrusted PDFs, malicious web origins (DNS rebinding / CSRF / XSS), local multi-user file snooping, and cloud-sync compromise:

- **Loopback & browser boundary:** Binds exclusively to `127.0.0.1`; enforces exact `Host`, `Origin`, `Sec-Fetch-Site`, CSP (`object-src 'none'`, `frame-ancestors 'none'`), sandboxed PDF serving (`Content-Security-Policy: sandbox`), and query-string redaction in access logs.
- **Session authentication:** Production service runs generate a `0o600` workspace master token (`>= 16` chars), validate `X-Axiom-Token` / `Authorization: Bearer` headers or HMAC-signed 24h `HttpOnly; SameSite=Strict` session cookies paired with `X-Axiom-CSRF`, rate-limit failed logins, and exchange single-use 60-second bootstrap codes when launched via `Axiom.app`.
- **Credential & workspace privacy:** Model API keys and backup encryption keys are stored in the macOS login Keychain via stdin hex input; workspace databases, PDFs, `.env`, and logs are restricted to `0o700` / `0o600`.
- **Untrusted PDF parsing & rendering isolation:** All PyMuPDF parsing, arXiv detection, and PNG rendering (capped at 16 MP) run in an env-scrubbed, resource-limited subprocess (`backend/core/pdf_worker.py`) wrapped in a macOS Seatbelt (`sandbox-exec`) profile denying network access and restricting filesystem writes/reads.
- **Client-side encrypted cloud backups:** Google Drive backup snapshots are encrypted client-side (`AXENC1`: AES-256-CBC + HMAC-SHA256) before writing `.zip.enc` archives into `CloudStorage`.
- **Outbound network & file guards:** Provider clients disable ambient proxies (`trust_env=False`) and redirects, enforce HTTPS for non-loopback hosts, block loopback ports targeting Axiom or local Zotero, restrict arXiv/Hugging Face redirects, and reject symlink/path traversal (`O_NOFOLLOW`) on Zotero imports.

### Out of Scope

- Multi-user authentication, role-based access control, or internet-facing hosting.
- Threat scenarios where an attacker already has local code execution as your OS user account (and therefore direct access to Keychain, `~/.auth_token`, or workspace SQLite files).
- Bugs inside third-party model providers, Google Drive for desktop, or Zotero Desktop outside Axiom's integration boundary.
