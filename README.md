# Axiom

> [!WARNING]
> **Single-user, loopback-only application (`127.0.0.1`).** Axiom is designed strictly for local use on your own computer. Never bind it to `0.0.0.0`, expose it over a LAN, or publish it on the public internet. See [SECURITY.md](SECURITY.md) for the full threat model and responsible disclosure policy.

Turn research papers into interactive knowledge graphs. Explore proofs, theorems, claims and definitions, follow their stated dependencies, and connect papers and ideas across projects.

Axiom runs locally on your computer. Offline extraction needs no API key; optional model-assisted extraction is available.

## What you can do

- Import PDFs or papers from Zotero Desktop.
- Organize papers into projects without duplicating their PDFs.
- Explore scientific dependencies and jump back to the source passage.
- Add, edit, delete and restore graph nodes and links; collapse cards to names.
- Build project maps connecting papers and your own ideas.

## Get started on macOS

Requires Python 3.11+ and Node 20.19+ (or Node 22.12+).

```sh
git clone https://github.com/kienle123/Axiom.git
cd Axiom
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
npm run build
cp .env.example .env
.venv/bin/python scripts/macos/service.py install --takeover-existing
```

Open [localhost:8000](http://127.0.0.1:8000), import a PDF, and select **Extract knowledge → Offline suggestions**. Review the proposed claims and connections against their sources.

The installer starts a background service at login. Research data stays in `~/Library/Application Support/Axiom/data/`, outside the checkout. See the [installation guide](docs/LOCAL_SERVICE.md) for the Applications launcher, service controls and backups.

## Keep in mind

Axiom is an early research tool. Extraction proposes structure and dependencies; it does not verify proofs or scientific validity. PDF text and equations can be incomplete, and scanned PDFs need external OCR. The app is designed for local, single-user use.

## Learn more

- [User guide](docs/USER_GUIDE.md) — projects, Zotero, mathematics, review and export.
- [MCP server guide](docs/MCP.md) — link Axiom to Antigravity, Gemini CLI, Claude, Claude Code, or Codex.
- [Google Drive backups](docs/BACKUPS.md) — save and restore your papers and graphs.
- [LLM setup and RAG roadmap](docs/LLM_RAG.md).
- [Scientific reading and recall UX specification](docs/SCIENTIFIC_READING_UX_SPEC.md) — proposed workflows and acceptance criteria.
- [Architecture](docs/ARCHITECTURE.md) and [evaluation](docs/EVALUATION.md).
- [Security policy](SECURITY.md) and [MIT license](LICENSE).
- [Development scripts](scripts/README.md) and [optional example paper](examples/README.md).

For development checks, download the [example fixture](examples/README.md), then run `npm test` and `npm run build`.
