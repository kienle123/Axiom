# Axiom Milestones & Work Graph

Single-source project ledger tracking shipped milestones, current operational baseline, and the dependency-ordered **Work Graph** across Axiom's upcoming feature tracks.

Last updated: `2026-12-19` · Current baseline: `main` @ `cad5bf8` (`51` commits · `DATABASE_VERSION = 4` · `SCHEMA_VERSION = "4.0"` · `W-02` pending commit).

## Progress Snapshot

| Track | Status | Anchors / Notes |
| --- | --- | --- |
| **Core Platform & Modular Architecture** | `Done` | `M0`, `M1`, `M4` — FastAPI workspace, SQLite `v3`, modular `backend/api/*` & `useWorkspace`, OpenAPI codegen |
| **Offline Extraction & Scattered-Support Retrieval** | `Done` *(Baseline)* | `M2` — Layout PDF parser, `.tex` refs, Stages 0–5 meta-algorithm, cross-paper discovery; open items in [ISSUES.md](ISSUES.md) |
| **Cluster-Gravity Graph Canvas** | `Done` | `M3` (`DEC-001`) — HTML5 `Flow` / `Hub` canvas, objective visual hierarchy, live physics controls |
| **Security Hardening & Open-Source Launch** | `Done` | `M5`, `M6` — Auth/CSRF/Keychain, `pdf_worker.py` rlimits + Seatbelt, `AXENC1` backups, hash-pinned lock, public repo + CI |
| **Loopback MCP Server** | `Done` | `M7` — 11 stdio MCP tools (`--readonly` support), [MCP.md](../docs/MCP.md) |
| **Local macOS Service Deployment** | `Done` | Live LaunchAgent running release `900f7ce3437bb75c44b3` (`W-02` `DATABASE_VERSION = 4` / `SCHEMA_VERSION = "4.0"`, `W-01`, Seatbelt PDF worker, `EXT-015` stdout isolation fix, and `M7` MCP server) |
| **Native Electron Desktop Shell** | `Done` | `M9` (`W-Desktop`, `DEC-003`) — Hardened Electron shell (`electron/`), `desktop:dev` + `desktop:build` (`Axiom.app`), opt-in `install_desktop.py` |
| **Scientific Reading & Recall UX** | `In Progress` | `M8` (`v0.4`, `DEC-002`) — [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) (`W-00` Done → **`W-01` Done**, **`W-02` Done** → **`W-03` Done**, `W-04` Ready → `W-10`) |
| **Quantitative Visualization System** | `Ready` | `M8` (`v0.5`) — [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) (`W-00` Done → **`W-02` Done** → `W-05` Ready → `W-06` → `W-07` → `W-11`) |
| **Grounded Cited RAG** | `Planned` | [LLM_RAG.md](../docs/LLM_RAG.md) (`W-09` after `W-02` / `W-08`) |

**Status legend:** `Done` (committed & verified on `main`) · `Ready` (dependencies & specs reconciled; ready to implement) · `In Progress` (active implementation) · `Spec Ready` (design drafted, awaiting alignment/execution) · `Blocked` (waiting on upstream dependency or decision) · `Planned` (scoped in roadmap) · `Deferred` (intentionally held / opt-in later) · `Open Ops` (local deployment/ops follow-up).

---

## 1. Completed Milestones Ledger (`M0`–`M9`)

| Milestone | Scope & Key Deliverables | Key Commits / Provenance | Primary Modules & Docs |
| --- | --- | --- | --- |
| **`M0` — Core Local App & Workspace Pipeline** | FastAPI + React/Vite local workspace, SQLite schema `v1`–`v3`, PDF ingestion & verbatim passages, reviewable proposal workflow, editable graphs with recoverable deletion, initial 1D equation plotter, Zotero importer, Google Drive backups & restore. | `27b1f3d`–`bbf9a1f` (`2966f8f`, `e13f810`, `3302576`) | [store.py](../backend/core/store.py), [models.py](../backend/core/models.py), [plotExpression.ts](../frontend/src/plotExpression.ts), [ZoteroImporter.tsx](../frontend/src/ZoteroImporter.tsx), [backups.py](../backend/workspace/backups.py) |
| **`M1` — Navigation, Performance & Engineering Hygiene** | Offline MiniLM semantic passage retrieval, split PDF peek & Quick Jump palette, N+1 query elimination + SQLite indexes + cached page images, Ruff/Prettier/ESLint setup, modularized `useWorkspace` & components, OpenAPI TypeScript codegen, Vitest, unified QA CLI. | `974658d`–`2a7ea42` (`3ac6796`, `b7ea993`, `639aa86`, `a32a159`) | [useWorkspace.ts](../frontend/src/hooks/useWorkspace.ts), [QuickJumpPalette.tsx](../frontend/src/QuickJumpPalette.tsx), [api.generated.ts](../frontend/src/api.generated.ts), [verify.py](../scripts/qa/verify.py) |
| **`M2` — Offline Extraction & Scattered-Support Meta-Algorithm** | Layout-aware 2-column/short-equation PDF parsing, Stages 0–5 scattered-support retrieval (BM25, PPR, MMR, 27x cache speedup), chunked hybrid LLM extraction, first-class `.tex` structural refs, Gaps UI + opt-in link promotion, cycle elimination (`2 -> 0`), stub proof dedup, sentence chunking, unique alias promotion (`26` edges), cross-paper discovery, 7-paper audit baseline. | `9cab2a4`–`c2a4285` (`64ac7c3`, `d1ff00b`, `0a8eac6`, `a8a56b8`, `58962cc`, `f6c5b92`, `f9bd0eb`) | [parsing.py](../backend/core/parsing.py), [chunking.py](../backend/extraction/chunking.py), [proof_links.py](../backend/extraction/proof_links.py), [OfflineAnalysis.tsx](../frontend/src/OfflineAnalysis.tsx), [ISSUES.md](ISSUES.md) |
| **`M3` — Cluster-Gravity Graph Canvas (`DEC-001`)** | 60fps HTML5 `<canvas>` renderer (`Flow` gravity for theory papers, `Hub` gravity for experimental/mixed), objective role/degree visual hierarchy, Obsidian-style physics sliders, smooth radial island wrapping, higher contrast, formal theorem links in Paper overview. | `d99bc91`–`eb324c7` (`1e5db37`, `6e007a4`) | [ClusterCanvas.tsx](../frontend/src/ClusterCanvas.tsx), [clusterLayout.ts](../frontend/src/clusterLayout.ts), [KnowledgeGraph.tsx](../frontend/src/KnowledgeGraph.tsx), [DECISIONS.md](DECISIONS.md) |
| **`M4` — Backend Modularization & TOML Configs** | Validated TOML extraction/service configs, `exp-nlp-v2`, macOS release pruning, split monolithic `main.py` into `backend/api/*`, split `experimental` & `pipeline` extraction modules into subpackages, modularized macOS service helpers. | `b63bad1`, `2da9f5a`, `fd9308d` | [config.py](../backend/core/config.py), [backend/api/](../backend/api), [backend/extraction/pipeline/](../backend/extraction/pipeline), [releases.py](../scripts/macos/releases.py) |
| **`M5` — Security Hardening Phases 1–3 (`H1`–`H4`, `M1`–`M5`, `G1`–`G5`)** | Loopback-only binding, Host/Origin/Fetch-Metadata & CSRF guards, signed 24h session tokens + single-use bootstrap codes + login throttling + Keychain secret storage, Ruff `S` Bandit lint rules, PyMuPDF env-scrubbed subprocess isolation with `rlimits` & 16 MP cap, `AXENC1` authenticated client-side encrypted Google Drive backups, 73/73 SHA-256 hash-pinned `requirements.lock` + `npm run security:check`, hardened macOS `Launcher.m` + `codesign --options runtime` + log rotation. | `d2eeec8`–`ada9acf` (`840a469`, `675b2c1`, `268b27a`, `df38bcb`) | [security.py](../backend/api/security.py), [auth.py](../backend/core/auth.py), [pdf_worker.py](../backend/core/pdf_worker.py), [backup_crypto.py](../backend/workspace/backup_crypto.py), [requirements.lock](../requirements.lock), [Launcher.m](../scripts/macos/Launcher.m) |
| **`M6` — Open-Source Release & macOS Seatbelt Sandboxing (Phase 4)** | MIT `LICENSE`, public `SECURITY.md`, `.github/CODEOWNERS`, Dependabot config, SHA-pinned CI workflow with checksum-verified `examples/hensen-2015.pdf`, cross-OS LibreSSL/OpenSSL 3 `AXENC1` portability, macOS `sandbox-exec` Seatbelt PDF worker isolation, history privacy scrub, branch protection + required CI check, public launch on `kienle123/Axiom`. | `36456fd`–`cc9d6bc` (`93368e2`, `85755ac`) | [LICENSE](../LICENSE), [SECURITY.md](../SECURITY.md), [ci.yml](../.github/workflows/ci.yml), [pdf_worker.py](../backend/core/pdf_worker.py) |
| **`M7` — Local Loopback MCP Server** | Stdio MCP server exposing 11 document, search, citation, and graph tools with `--readonly` / `AXIOM_MCP_READONLY=1` mode, loopback HTTP client, setup documentation, and automated tests. | `cad5bf8` | [backend/mcp/](../backend/mcp), [MCP.md](../docs/MCP.md), [test_mcp.py](../tests/test_mcp.py) |
| **`M8` — Reconciled Product Specs & `DEC-002` Architecture** | Drafted and aligned both specs ([SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) `v0.4`, [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) `v0.5`) and locked `DEC-002` via interactive HTML mockups: 3 primary tabs (`Graph \| Read \| Review`), existing `WorkspaceSidebar` + `PaperOutline`, default `Paper Brief` right rail (with MCP context handoff), `Gaps` folded into `Graph`, zero PDF Region Box clutter, and unified SQLite `v4` scope. | `DEC-002` (`2026-12-16`) | [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md), [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md), [DECISIONS.md](DECISIONS.md) |
| **`M9` — Hardened Electron Desktop Shell (`DEC-003`)** | Native desktop window wrapping Axiom's loopback UI (`electron/main.mjs`, `security.mjs`, `backend.mjs`, `menu.mjs`, `preload.cjs`), LaunchAgent `axiomctl start --with-auth` integration + local `.venv` fallback, sandboxed renderer, allowlisted `?view=visualize` & PDF child windows, macOS icon & `electron-builder` `.app` packaging, opt-in installer, and automated security unit tests. | `DEC-003` (`2026-12-18`, pending commit) | [electron/main.mjs](../electron/main.mjs), [electron/security.mjs](../electron/security.mjs), [electron/backend.mjs](../electron/backend.mjs), [electron-builder.yml](../electron-builder.yml), [install_desktop.py](../scripts/macos/install_desktop.py), [electron-security.test.mjs](../tests/electron-security.test.mjs) |

> [!NOTE]
> **Operational Note:** The installed local macOS LaunchAgent is live on release `900f7ce3437bb75c44b3` (`W-02` SQLite `v4` migration, `W-01` UI, macOS Seatbelt PDF worker, `EXT-015` stdout isolation fix, and `M7` MCP tooling). Redeploy anytime via `.venv/bin/python scripts/macos/service.py install` after workspace updates.

---

## 2. Project Work Graph

### 2A. End-to-End Dependency Graph

```mermaid
flowchart TD
    M07["M0-M7: Shipped Foundation (Core, Extraction, Canvas, Security, MCP)"]
    W00["W-00: Spec Reconciliation & 1280x720 Pane Budget (Done)"]

    M07 --> W00

    subgraph Parallel_Immediate["Immediate Parallel Tracks (Zero Schema Churn vs Schema v4)"]
        W01["W-01: UX P0-UI - 3-Tab Shell + Paper Brief, Dedup A2, Docked G1 (Done)"]
        W02["W-02: Unified SQLite v4 Migration & Backup Format Integration (Done)"]
    end

    W00 --> W01
    W00 --> W02

    subgraph Reading_UX_Track["Scientific Reading & Recall Track"]
        W03["W-03: UX P1 - Resume Investigation M1, Memory Cards M2, 3-Axis R1 (Done)"]
        W04["W-04: UX P1 - Passage Precision D1 & Adaptive Outlines D2"]
        W10["W-10: UX P2 - Active Recall M3 & Cross-Paper Comparison C1"]
    end

    subgraph Viz_Track["Quantitative Visualization Track"]
        W05["W-05: Viz 1A - Safe Math Engine, 5-Gate Validator, Preview/Save API & MCP, Workbench"]
        W06["W-06: Viz 1B - Derivation Diff & Proof Spine, Stress-Test Counterexamples"]
        W07["W-07: Viz 1C - 2D Region, Complex Domain, Templates, Offline HTML/ZIP Export"]
        W11["W-11: Viz Phase 2 - Opt-In Tier 2 Sandboxed HTML Applets"]
    end

    subgraph Extraction_RAG_Track["Extraction & Grounded Research Track"]
        W08["W-08: Extraction Upgrades - Joint Premises/Routes A1-A2, Anchor Roles, EXT-106..111"]
        W09["W-09: Grounded Cited RAG - FTS5 Claims/Passages, Graph Context, Research API"]
    end

    W01 --> W03
    W02 --> W03
    W01 --> W04
    W02 --> W04
    W03 --> W10
    W04 --> W10
    W08 --> W10

    W01 --> W05
    W02 --> W05
    W05 --> W06
    W06 --> W07
    W07 --> W11

    W02 --> W08
    W08 --> W03
    W02 --> W09
    W08 --> W09
```

### 2B. Critical Path & Parallel Lanes (Next Three Increments)

```mermaid
flowchart LR
    W00["1. W-00: Reconcile Specs & Pane Budget (Done)"] --> W01["2A. W-01: UX P0-UI 3-Tab Shell + Paper Brief (Done)"]
    W00 --> W02["2B. W-02: Unified SQLite v4 + Backup Design (Done)"]
    W01 --> W03["3A. W-03: UX P1 (Resume, Notes, 3-Axis Review) (Done)"]
    W02 --> W03
    W01 --> W05["3B. W-05: Viz 1A (Engine, Validator, API/MCP, Workbench)"]
    W02 --> W05
    W02 --> W08["3C. W-08: Extraction Premise Groups, Anchor Roles & EXT-106..111"]
```

---

## 3. Work Package Backlog (`W-00`–`W-11`)

| ID | Work Package | Track | Status | Depends On | Spec / Ledger Source | Key Deliverables & Exit Gate |
| --- | --- | --- | --- | --- | --- | --- |
| **`W-00`** | **Spec Reconciliation & `DEC-002` Layout Lock** | Cross-Cutting | `Done` | `M8` | [DECISIONS.md](DECISIONS.md) (`DEC-002`), [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) `v0.4`, [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) `v0.5` | Locked 3-tab shell (`Graph \| Read \| Review`), existing sidebars + default `Paper Brief` right rail, `Gaps` inside `Graph`, `1280 × 720` pane coordinator, shared `argumentProjection` reuse, `R1`/epistemic orthogonality, and unified `v4` schema scope. |
| **`W-01`** | **UX P0-UI (3-Tab Shell + `Paper Brief`, Zero Migration)** | Reading UX | `Done` | `W-00` | [DECISIONS.md](DECISIONS.md) (`DEC-002`), [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) §2–3 | Non-blocking `Graph` extraction landing + `PaperBrief` default right rail (`argumentProjection.ts`); `3 tabs` (`Graph \| Read \| Review`) with `Gaps` inside `Graph`; `G1` Cards default for small paths & non-occluding docked `.canvas-dock`; `A2` parallel-edge grouping (`1 prerequisite · 2 relationships`), `"Why does this follow?"` disclosure, `"FIG."` warning, `"No connection recorded"`, and `1280px` pane coordinator. |
| **`W-Desktop`** | **Hardened Electron Desktop Shell (`M9`)** | Desktop Shell | `Done` | `M5`, `M7` | [DECISIONS.md](DECISIONS.md) (`DEC-003`), [electron/main.mjs](../electron/main.mjs) | Sandboxed Electron desktop window (`desktop:dev` + `desktop:build`), LaunchAgent reuse + dev fallback, strict navigation/permission/download policies, standard macOS menu & Dock lifecycle, opt-in `/Applications` installer, and `tests/electron-security.test.mjs`. |
| **`W-02`** | **Unified SQLite `DATABASE_VERSION = 4` Migration** | Data & Security | `Done` | `W-00` | [store.py](../backend/core/store.py), [models.py](../backend/core/models.py), [visualization_files.py](../backend/workspace/visualization_files.py), [test_v4_migration.py](../tests/test_v4_migration.py) | Coordinated schema bump (pending commit) adding `node_visualizations`, `paper_reading_state`, `paper_notes`, `R1` backward-compatible `Evaluations` mapping (`map_evaluations_to_r1`), additive `Anchor.role`/`precision` + `PremiseGroup` edge persistence (`A1`/`A2`), `SCHEMA_VERSION = "4.0"`, OpenAPI regen, and [backups.py](../backend/workspace/backups.py) / [migration.py](../backend/workspace/migration.py) visualization artifact SHA-256 + `AXENC1` round-trip tests. |
| **`W-03`** | **UX P1 — Resume, Memory Cards & 3-Axis Review** | Reading UX | `Done` | `W-01`, `W-02` *(enhanced by `W-08`)* | [reading.py](../backend/api/reading.py), [readingMemory.ts](../frontend/src/readingMemory.ts), [PaperBrief.tsx](../frontend/src/components/PaperBrief.tsx), [Inspector.tsx](../frontend/src/Inspector.tsx), [test_reading_ux.py](../tests/test_reading_ux.py) | Per-paper **Resume investigation** persisted in SQLite (`M1`, guarded against overwrite on open/recap + removed-node fallback); **Memory card** with 6 optional prompts + `30s`/`2m`/`5m` **Remind me** recaps preserving personal text & caveats (`M2`); independent *Extraction accuracy* / *Scientific assessment* / *Personal understanding* toggles (`R1`) without bumping `nodes.version` (pending commit). |
| **`W-04`** | **UX P1 — Passage Precision & Adaptive Outlines** | Reading UX | `Ready` | `W-01`, `W-02` | [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) §4 (`D1`, `D2`) | Comfortable-width **Read** view, equation/figure/caption anchors with explicit precision labels (`coarse` vs `exact`), separate statement vs proof jumps, selection quick-actions (`D1`), and non-destructive paper-type outline filters (`D2`). |
| **`W-05`** | **Viz Increment 1A — Engine, Validator, API/MCP & Core Modalities** | Visualization | `Ready` | `W-01`, `W-02` | [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) §3–8, §10 | Parity-tested `math_eval.py` + `plotExpression.ts` v2; 5-gate validator; ephemeral in-memory preview store (`Option A`); `backend/api/visualizations.py`; 4 MCP viz tools (`axiom_*_visualization`); docked Workbench (reusing `W-01` `argumentProjection` in Proof Spine) supporting `anatomy`, `1d_curve`, and `2d_regime_atlas` with Tier 0 baseline & **Save to node**. |
| **`W-06`** | **Viz Increment 1B — Derivation Diff & Stress-Tester** | Visualization | `Planned` | `W-05` | [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) §3.2, §3.4, §10 | Step-by-step `derivation` diff scrubber + Tier 0 Proof Spine tab; `stress_test` sliders with `valid_interval` violation zones, live hypothesis guards, and numerical counterexample verification before save. |
| **`W-07`** | **Viz Increment 1C — Remaining Templates & Offline Exports** | Visualization | `Planned` | `W-06` | [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) §3.3, §8.2, §10 | Declarative `2d_region`, `complex_domain_color`, `distribution`, `parametric_2d`, `discrete_compare`, and `toy_template` presets; self-contained HTML & per-paper `.zip` exports with inlined local KaTeX; optional in-app **Explain Visually** generator. |
| **`W-08`** | **Extraction Quality & Structural Semantics Upgrades** | Extraction | `Ready` | `W-02` | [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) §6, [ISSUES.md](ISSUES.md) | Populate premise groups (`joint_and` vs `alternative_route`), anchor `role` & `precision`, panel-level figure/caption metadata, and resolve open items `EXT-103`, `EXT-106`, `EXT-107`, `EXT-109`, `EXT-111`; benchmark against Section 6 cases + unseen non-quantum papers. |
| **`W-09`** | **Grounded Cited Research RAG** | RAG / Research | `Planned` | `W-02`, `W-08` | [LLM_RAG.md](../docs/LLM_RAG.md) | Transactional FTS5 indexes over passages + canonical claims; bounded 1–2 hop graph context packets preserving premise conjunctions & review state; `POST /api/research/query` with strict citation-ID validation, consent prompt, and persisted query trace. |
| **`W-10`** | **UX P2 — Active Recall & Cross-Paper Comparison** | Reading UX | `Planned` | `W-03`, `W-04`, `W-08` | [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) §5 (`M3`, `C1`) | Optional hidden-step active recall prompts with opt-in review rating (`M3`); side-by-side cross-paper comparison preserving units, parameter regimes, missing data flags, and saving comparison notes (`C1`). |
| **`W-11`** | **Viz Phase 2 — Opt-In Tier 2 Sandboxed Applets** | Visualization | `Deferred` | `W-07` | [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) §1.4, §8.2, §10 | Null-origin `<iframe sandbox="allow-scripts">` HTML micro-applets with static scanner, local KaTeX injection, SHA-256 content-addressed `visualizations/` disk storage, and `AXENC1` encrypted backup verification. |

### Unified `DATABASE_VERSION = 4` Contract (`W-02`)

| Additive Table / Field Group | Owner Track | Purpose & Invariants |
| --- | --- | --- |
| **`node_visualizations` + `visualizations/`** | Visualization (`W-05`–`W-07`, `W-11`) | Stores saved declarative `spec_json`, optional SHA-256 content-addressed HTML metadata (`html_sha256`, `html_bytes`), `epistemic`, `review_state`, `source_node_version`; `review_state` stays orthogonal to `R1`, and only substantive scientific content edits trigger staleness. |
| **`paper_reading_state`** | Reading UX (`W-03`, `M1`) | Per-paper last meaningful investigation state (selected result, proof route/row, dependency direction, layout/zoom/pan, expanded steps, PDF page/scroll, active question, plus optional active Visualization Workbench item/modality), persisted across restarts and never overwritten by recap views. |
| **`paper_notes` (paper + per-result takeaways)** | Reading UX (`W-03`, `M2`) | Stores local personal memory-card prompts and per-paper / per-result takeaways; regenerating recaps or re-extracting a paper never overwrites reader-authored text. |
| **`R1` 3-Axis Compatibility Mapping** | Reading UX (`W-03`, `R1`) | Backward-compatible mapping from existing `Evaluations(extraction_fidelity, evidence_quality, scientific_validity)` into *Extraction accuracy*, *Scientific assessment*, and *Personal understanding* without mutating historical records. |
| **Additive Anchor & Premise Metadata** | UX + Extraction (`W-04`, `W-08`, `A1`/`A2`, `D1`) | Optional `Anchor.role` (`statement`, `proof`, `application`), `Anchor.precision` (`exact`, `paragraph`, `caption`, `panel`, `page`), and premise-group / alternative-route metadata; missing metadata renders honestly without guessed logic. |
| **Backup, Export & Migration Hookups** | Data & Security (`W-02`) | Pre-migration SQLite snapshot, `GET /api/export` bumped to `schema_version = "4.0"`, and [backups.py](../backend/workspace/backups.py) / [migration.py](../backend/workspace/migration.py) packaging + SHA-256 integrity verification (`AXENC1` round-trips). |

---

## 4. Architectural Convergence Points & Open Decisions

1. **Coordinated `v4` Schema Bump (`Locked in W-00` → `W-02`):** Both [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md) and [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md) land their SQLite and backup additions in one `DATABASE_VERSION = 4` migration (`W-02`), while `W-01` (UX P0-UI) stays strictly zero-migration.
2. **Strict `1280 × 720` Pane Budget & 3-Tab Shell (`Locked in W-00` / `DEC-002`):** Keep 3 primary tabs (`Graph | Read | Review`), toggle `OfflineAnalysis` (`Gaps`) inside **Graph**, preserve existing `WorkspaceSidebar` + collapsible `PaperOutline` + right contextual rail (**Paper Brief** by default, **Inspector** on selection, **Visualization Workbench** docked in `W-05`). At `≤ 1360px`, auto-collapse `WorkspaceSidebar` first and temporarily hide `PaperOutline` when `Split PDF` or an expanded Workbench opens alongside the right rail (restoring it on close).
3. **Shared Dependency Projection & Orthogonal Review (`Locked in W-00`):** `W-01` defines one shared `argumentProjection` module reused by Visualization's Proof Dependency Spine (`W-05`/`W-06`); visualization `review_state` never mutates `R1`, and `R1`/personal-note edits never mark saved visuals stale.
4. **Palette Boundary & Honest UX Degradation (`Locked in W-00`):** Axiom chrome/graphs retain muted green (`G1`), while Visualization Workbench plots/anatomy use Okabe–Ito paired with patterns/symbols. `W-01` degrades honestly (`No connection recorded`, unlinked items visible) independently of `W-08`.
5. **Open Decisions to Confirm Next:**
   - **Priority order after `W-00`:** Start with `W-01` (UX P0-UI) first, `W-02` + `W-05` (Viz 1A) first, or run `W-01` and `W-02` concurrently?
   - **Tier 2 scope (`W-11`):** Keep optional Tier 2 sandboxed HTML micro-applets on the roadmap for Phase 2, or restrict Axiom permanently to declarative Tier 0/1 specs?
   - **Spec commits (`M8`):** Commit reconciled [SCIENTIFIC_READING_UX_SPEC.md](../docs/SCIENTIFIC_READING_UX_SPEC.md), [VISUALIZATION_SPEC.md](../docs/VISUALIZATION_SPEC.md), and `PROJECT/MILESTONES.md` together now?

---

## 5. Maintenance Rules

1. **Preserve Factual Provenance:** Cite only verified commit hashes, observed metrics, and existing file paths; never state unverified claims as shipped.
2. **Keep Repository Privacy-Safe:** Use relative paths only inside `PROJECT/` and `docs/` — never commit personal home-directory paths, raw tokens, or private audit internals (`tests/test_security.py`).
3. **Sync Status on Merge:** Update the Progress Snapshot, Completed Milestones Ledger, and Backlog statuses whenever a `W-*` work package lands; record major design commitments in [DECISIONS.md](DECISIONS.md) and extraction regressions in [ISSUES.md](ISSUES.md).
