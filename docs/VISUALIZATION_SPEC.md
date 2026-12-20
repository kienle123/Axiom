# Axiom Quantitative Visualization System — Spec

Status: **v0.5 (aligned with `DEC-002`, [SCIENTIFIC_READING_UX_SPEC.md](./SCIENTIFIC_READING_UX_SPEC.md) & [PROJECT/MILESTONES.md](../PROJECT/MILESTONES.md))** — covers **Option A (ephemeral previews until explicit Save)**, **MCP-first Tier 1 authoring**, `mirareru` visual archetypes/guardrails, and **per-paper HTML packaging & backup integration**.

---

## 1. Overview, Scope & Invariants

### 1.1 Goal
Help readers understand theorems, derivations, and quantitative results in any paper by turning knowledge-graph nodes into focused, source-grounded, interactive visual explanations.

### 1.2 Domain scope
**Domain-agnostic** across any field centered on quantitative reasoning (pure/applied mathematics, physics, statistics/ML, economics/game theory, optimization, signal processing, control, engineering, computational biology). Visualization logic must never assume physics. Although [models.py](../backend/core/models.py#L66-L84) defaults `Knowledge.domain` to `"physics"`, the visualization pipeline treats `domain` only as an optional hint and never branches on that default.

### 1.3 Current baseline
Axiom ships a safe, AST-compiled 1D scalar curve/inequality popup plotter in [plotExpression.ts](../frontend/src/plotExpression.ts), [VisualizationWindow.tsx](../frontend/src/VisualizationWindow.tsx), and [NodeVisualization.tsx](../frontend/src/NodeVisualization.tsx), launched from [Inspector.tsx](../frontend/src/Inspector.tsx).

Limits: it handles only explicit scalar `y = f(x)` expressions, one curve at a time, in a popup window. Real theorems and derivations usually involve multi-parameter regime boundaries, inequalities, discrete/algebraic machinery, high-dimensional projections, or multi-step proofs.

### 1.4 Non-negotiable invariants
| Invariant | Meaning |
| --- | --- |
| **Epistemic honesty** | Visualizations build intuition; they never verify proofs or mutate accepted nodes, edges, or source anchors. Every view displays an explicit badge: `exact_paper`, `derived_from_graph`, or `illustrative_toy`. |
| **Explicit Save by default (Option A)** | Neither Tier 0 views nor Tier 1 previews persist to SQLite or disk automatically. Previews stay in bounded server memory until the user clicks **Save to node** (or explicitly asks an MCP agent to save). |
| **Offline-first baseline** | Tier 0 works with zero network and zero API keys; saved Tier 1 and Tier 2 visuals render 100% offline with zero LLM or CDN calls. |
| **No arbitrary code execution (Tiers 0–1)** | Never `eval()` or `new Function()` on paper or agent/LLM strings (preserving [plotExpression.ts](../frontend/src/plotExpression.ts#L83-L85)). Every expression is compiled through Axiom's deterministic AST engine. |
| **Sandboxed escape hatch (Tier 2)** | Any optional custom HTML/SVG/Canvas widget (Phase 2, opt-in) runs strictly inside a null-origin `<iframe sandbox="allow-scripts">` with locked-down CSP and locally bundled KaTeX (no CDN). |
| **Provenance & staleness tracking** | Every visual records `source_node_version`; every referenced `node_id` / `passage_id` is verified against SQLite before a preview is accepted or saved. |

---

## 2. Architecture: Modalities × Authoring/Execution Tiers

The system separates **Authoring** (Agent via MCP or optional in-app LLM) from **Validation & Deterministic Execution** (Axiom backend + frontend).

```mermaid
flowchart TD
    G["Node + 1-hop neighborhood + PDF passages"] --> T0["Tier 0: Deterministic local engine"]
    G --> MCP["Linked MCP Agent (with mirareru) or optional In-App LLM"]
    MCP -->|"JSON VisualizationSpec"| V["5-Stage Pre-Commit Validator + math_eval.py"]
    V -->|"422 diagnostics (agent self-corrects)"| MCP
    V -->|"Valid preview"| MEM["In-Memory Preview Store (ephemeral, excluded from export)"]
    MEM -->|"Explicit Save to node / axiom_save_visualization"| DB[("SQLite node_visualizations v4 + per-paper visualizations/")]
    T0 --> WB["Visualization Workbench (Docked Drawer + Pop-out)"]
    MEM --> WB
    DB --> WB
```

---

## 3. Five Visual Modalities *(Enriched by `mirareru`)*

### 3.1 `anatomy` — Equation & Notation Anatomy *(universal fallback)*
- **Best for:** every node with LaTeX or a mathematical claim — especially when an expression is non-plottable.
- **Interactive features:**
  - Color-coded sub-expression segments by semantic role (`output`, `input`, `parameter`, `operator`, `constraint`, `error_term`, `normalization`, `assumption_guard`) with Okabe–Ito accents paired with underline patterns.
  - Symbol inspector resolving definitions, mathematical type, dimensions/units, and clickable links to graph nodes (`concept`, `mathematical_relation`, `assumption`) and PDF passages.
  - Regime / term-dominance breakdown (`x → 0`, `x → ∞`, `N → ∞`, `ε → 0`) showing which terms control each asymptotic limit.

### 3.2 `derivation` — Step-by-Step Derivation Diff & Proof Spine
- **Best for:** `derivation`, `proof`, `theorem`, `lemma`, `proposition`, `corollary`.
- **Derivation Diff view:** ordered sequence $S_0 \to S_1 \to \dots \to S_k$ highlighting exact changed sub-expressions, classifying each move (`definition`, `substitution`, `algebraic_rewrite`, `inequality_bound`, `approximation`, `limit`, `theorem_application`), and linking to the justifying graph node or PDF passage.
- **Proof Dependency Spine (Tier 0 + Tab):** focused read-only DAG of the node's prerequisite neighborhood partitioned into **Assumptions**, **Definitions**, **Intermediate Results**, and **Target Result**, with jump-to-node and jump-to-passage actions. Reuses the shared `argumentProjection` dependency projection from `W-01` ([SCIENTIFIC_READING_UX_SPEC.md](./SCIENTIFIC_READING_UX_SPEC.md) `A1`/`A2`) — grouping parallel edges (`1 prerequisite · N relationships`), flagging missing links (`No connection recorded`), and never inferring joint necessity vs. alternative sufficiency from arrows alone.

### 3.3 `quantitative_plot` — Multi-Dimensional Safe Plotter
Upgrades [plotExpression.ts](../frontend/src/plotExpression.ts) with **7 declarative chart types**:

| Plot type | Capabilities & `mirareru` visual primitives |
| --- | --- |
| `1d_curve` | 1–6 overlaid curves/inequalities (dash/shape + feasible-region shading), per-axis `linear` / `log` toggle, crosshair readout, anchored `markers[]` for reported values/thresholds |
| `2d_regime_atlas` | 2D `(x, y)` plane (linear or log-log) partitioned by competing `terms[]` or analytical boundaries $F_i(x, y; \theta) = 0$; labels dominant scaling law per region, provides a draggable probe, and displays **local log-derivative sensitivities** $\partial \log B / \partial \log \theta_i$ |
| `2d_region` | Shaded feasibility/stability regions ($g_i(x, y; \theta) \ge 0$) + scalar contour/heatmap + live probe status |
| `parametric_2d` | Parametric trajectories $(x(t; \theta), y(t; \theta))$ with directional markers |
| `discrete_compare` | Integer-indexed sequences $a_n$ and term-contribution bars |
| `distribution` | 1D PDF/CDF/PMF overlays with shaded quantile/tail regions |
| `complex_domain_color` | Complex plane $z = x + iy$ evaluating safe complex arithmetic (`re`, `im`, `abs`, `arg`, `conj`, `exp`, `log`, rational functions/resolvents) with luminance ($\log|w|$) + cyclic hue ($\arg(w)$) to reveal poles, zeros, and branch cuts |

### 3.4 `stress_test` — Assumption Stress-Tester & Counterexample Explorer
- **Hypothesis guards:** each assumption becomes a live predicate (`predicate_expr`) displaying `Held`, `Boundary`, or `Violated` (shape + color + label).
- **Out-of-domain sliders:** every parameter declares `[min, max]` plus `valid_interval: [v_min, v_max]`, visually marking the *"Hypothesis violated"* zone on the slider track.
- **Verifiable presets:** spec supplies both a `valid_point` and a `violation_point` (checked numerically by Gate 4 before acceptance), rendered as one-click *"Jump to valid"* / *"Jump to counterexample"* buttons.

### 3.5 `toy_template` — Declarative Low-Dimensional Templates *(zero arbitrary JS)*
For abstract algebraic, dynamical, optimization, or operator-flow objects that aren't scalar plots:
- `vector_field_2d` — `(dx/dt, dy/dt)` streamlines + numerical fixed-point finding + Jacobian eigenvalue classification (`sink`, `source`, `saddle`, `center`).
- `matrix_2x2` — parameterized $2 \times 2$ entries showing unit-circle image ellipse, real eigenvectors/singular vectors, determinant, trace, and eigenvalues.
- `loss_surface_2d` — scalar objective $f(x, y; \theta)$ contours + clickable starting point running live gradient descent / Newton trajectories.
- `state_graph` — declarative nodes + directed/weighted channels (causal DAGs, Markov chains, signal-flow / scattering networks, small Tanner/Cayley rings) with interactive state or fault/error toggling.

---

## 4. Safe Expression Engine (Shared TS + Python Grammar)

Maintained in parallel in [plotExpression.ts](../frontend/src/plotExpression.ts) and `backend/core/math_eval.py` so the backend can validate and dry-run every formula using the **exact same grammar** the frontend executes:

- **Identifiers:** subscripts (`x_0`, `k_B`, `p_{min}`, `C_in`), Greek letters, constants (`pi`, `e`, `i` in `complex_domain_color`).
- **Functions:** trig / inverse / hyperbolic, `exp`, `ln`, `log2`, `log10`, `sqrt`, `cbrt`, `abs`, `sign`, `floor`, `ceil`, `min`, `max`, `clamp`, `erf`, bounded `gamma`.
- **Piecewise & Predicates:** `piecewise(cond1, expr1, ..., default)` plus relational/boolean operators (`<`, `<=`, `>`, `>=`, `and`, `or`, `not`).
- **Bounded numerical operators (strict DoS caps):**
  - `sum(k, a, b, expr)` — max 500 iterations.
  - `prod(k, a, b, expr)` — max 200 iterations.
  - `int(t, a, b, expr)` — fixed 32-point Gauss–Legendre quadrature.
  - `diff(t, expr)` — central finite difference.
- **Execution budget:** max 250k AST node evaluations / $\le 50\text{ ms}$ per interactive drag frame, with NaN and pole clipping.

---

## 5. Execution Tiers & Persistence Model (Option A)

### Tier 0 — Deterministic Instant Baseline *(offline, ephemeral)*
Computed automatically on demand whenever a node opens (zero LLM calls, nothing written to SQLite or disk unless the user edits ranges/notes and explicitly saves):
- Auto-plots any single or multi-expression scalar formula parseable by `plotExpression.ts`.
- Renders the **Proof Dependency Spine** directly from graph edges.
- Populates a starter **Anatomy** symbol lookup table from linked `concept` nodes.

### Tier 1 — Agent/LLM Declarative Specs *(ephemeral preview by default; explicit Save)*
- **Primary Authoring Path — Linked MCP Client:** Any MCP-connected session (Antigravity, Claude Code, Codex, Gemini CLI — see [MCP.md](./MCP.md)) reads the node + passages (`axiom_get_node`, `axiom_get_passages`), optionally tightens missing graph fields (`axiom_update_node`), applies the `mirareru` visualization skill guidelines, and calls **`axiom_preview_visualization`**.
- **Optional In-App Path (later increment):** **Explain Visually** button using [providers.py](../backend/extraction/providers.py) submits to the exact same preview pipeline.
- **Option A Lifecycle (No Unwanted Database or Disk Clutter):**
  1. Validated specs enter a bounded server-side **in-memory preview store** (LRU max 50 previews, TTL 24h, excluded from SQLite, `visualizations/`, `GET /api/export`, and encrypted backups).
  2. The Workbench renders the preview immediately with a clear **`Unsaved preview`** banner and **Save to node** / **Dismiss** buttons.
  3. Only when the user clicks **Save to node** (or explicitly asks the MCP agent to promote/save via **`axiom_save_visualization`**) is the spec persisted into SQLite `node_visualizations` (and any HTML artifact written to `<data_dir>/visualizations/`).
  4. **Never lose an iteration:** `axiom_preview_visualization` supports replacing a `preview_id`, so refining a plot in chat updates the live preview cleanly before you save.

### Tier 2 — Opt-in Sandboxed Micro-Applet *(Phase 2, optional)*
Only for truly bespoke geometry/combinatorics (e.g., arbitrary stabilizer parity-check rings, hyperbolic Poincaré tilings, animated multi-port scattering) that `toy_template` cannot capture:
- Disabled unless explicitly enabled; always badged **`Illustrative simulation`**.
- Rendered inside `<iframe sandbox="allow-scripts" srcdoc="…">` (no `allow-same-origin`, `allow-forms`, `allow-popups`, `allow-top-navigation`).
- Strict CSP (`default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;`) using **locally bundled KaTeX** (zero external CDNs).
- Pre-flight static scanner blocks network, storage, and parent-window APIs plus enforces the raw-`$` SVG check.

---

## 6. Five-Stage Deterministic Validator (`backend/visualizations/validator.py`)

Every Tier 1 `preview`, `save`, or `PATCH` passes all 5 gates before entering preview memory or SQLite. Failures return `HTTP 422` with structured field-level diagnostics so an MCP agent (or in-app retry loop, max 1 auto-repair) can immediately fix and resubmit:

| Gate | Checks performed |
| --- | --- |
| **1. Strict Schema** | Pydantic `StrictModel` (`extra="forbid"`), valid discriminated `modality` / `epistemic` enums, bounded array lengths |
| **2. Referential Integrity** | Every `linked_node_id`, `justification_node_id`, and `passage_id` resolves to an active (non-archived) record in SQLite |
| **3. Safe AST & Numerical Dry-Run** | Every formula parses cleanly in `math_eval.py`, references only declared variables/parameters, obeys op caps, and evaluates to finite values on $\ge 20\%$ of default domain samples |
| **4. Stress-Test Consistency** | Every guard predicate is `True` at `valid_point`, at least one guard is `False` at `violation_point`, and if `expect_conclusion_fails: true`, `lhs` vs `rhs` actually fails the inequality at `violation_point` |
| **5. Rendering & Calmness Audit (`mirareru`)** | Rejects raw `$...$` or LaTeX commands inside SVG plain-text labels; checks balanced KaTeX delimiters; caps sliders ($\le 6$) and curve/term counts ($\le 6$) per view |

---

## 7. Workbench UX (`mirareru` Calmness Rules)

- **Navigation & Inspector integration ([Inspector.tsx](../frontend/src/Inspector.tsx)):** Launches inside the right contextual rail (swapping cleanly with `Paper Brief` / `Inspector`, or via pop-out `?view=visualize`) from eligible `theorem`, `lemma`, `proposition`, `corollary`, `derivation`, `proof`, `model`, `mathematical_relation`, and `claim` nodes in **Graph**, **Read**, or **Review** (never hidden just because 1D scalar parsing fails, and never adding a 4th top-level paper destination alongside `DEC-002`'s 3 destinations in [SCIENTIFIC_READING_UX_SPEC.md](./SCIENTIFIC_READING_UX_SPEC.md)). Shows compact chips for saved visuals + unsaved preview count.
- **Docked Right-Rail Drawer (default) + Pop-out (`?view=visualize`):** Avoids browser popup blockers and supports clicking any symbol, regime, or proof-spine node to jump directly to that node or highlighted PDF passage.
- **Viewport & Layout Discipline:** At `≤ 1360px` (covering `1280 × 720`), auto-collapse `WorkspaceSidebar` first and temporarily hide `PaperOutline` when `Split PDF` or an expanded Workbench opens alongside the right rail (restoring `PaperOutline` on close); at `≥ 1440px`, sidebars + Graph + Workbench sit side by side cleanly. Inside the Workbench itself, keep at most **2 panes**: **1 primary visual stage ($\ge 65\%$ area)** + **1 calm control/explanation rail** (2–4 key sliders, epistemic badge, grounded source quote toggle, and **Save to node** / **Verify** / **Flag** controls). Additional modalities on the same node live in clean top tabs rather than stacked multi-dashboard clutter.
- **Colorblind-Safe Encoding & Palette Boundary:** Axiom app chrome, navigation, and graph UI retain the existing muted-green palette (`G1`); quantitative plots, regime atlases, and equation anatomy inside the Visualization Workbench use the Okabe–Ito palette always paired with dash style, marker shape, or hatching/underline patterns. KaTeX renders strictly via local KaTeX (`trust: false`) in HTML overlays rather than inside `<svg><text>`.
- **Orthogonal Review & Content-Only Staleness:** Visualization `review_state` (`unreviewed | verified | flagged`) and `epistemic` badges are strictly orthogonal to `R1`'s three scientific dimensions (*Extraction accuracy*, *Scientific assessment*, *Personal understanding*) — verifying or flagging a visual never mutates `R1`, and editing `R1` assessments or personal `notes` alone never triggers visual staleness. When `current_node.version > source_node_version` due to substantive scientific content edits (`statement`, `latex`, `conditions`, `parameters`, `assumptions`, `anchors`), saved visuals display a non-blocking *"Source node changed — Refresh visual"* banner without overwriting user edits or pinned settings.

---

## 8. Data Model, On-Disk Packaging, API & MCP Tools

### 8.1 SQLite schema ([store.py](../backend/core/store.py), unified `W-02` migration `DATABASE_VERSION = 3 → 4`)
Executed as the **unified `W-02` migration** shared with [SCIENTIFIC_READING_UX_SPEC.md](./SCIENTIFIC_READING_UX_SPEC.md) (which also adds `paper_reading_state` — remembering an open visualization ID/modality for `M1` Resume Investigation — `paper_notes`, `R1` evaluation compatibility, and additive anchor/premise-group metadata) rather than a visualization-only migration. Scientific tables (`nodes`, `edges`, `revisions`) stay untouched; the additive migration creates a pre-migration SQLite backup snapshot and bumps `GET /api/export` to `schema_version = "4.0"`. See [ARCHITECTURE.md](./ARCHITECTURE.md) for existing database conventions.

Keyed by `entity_id` (matching `graph_customizations`, not a strict `nodes`-only FK) so visuals can attach cleanly to both **accepted nodes** and **pending node proposals**:

```sql
CREATE TABLE IF NOT EXISTS node_visualizations (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL,
  document_id TEXT REFERENCES documents(id),
  modality TEXT NOT NULL CHECK(modality IN
    ('anatomy','derivation','quantitative_plot','stress_test','toy_template','toy_applet')),
  tier INTEGER NOT NULL CHECK(tier IN (0,1,2)),
  epistemic TEXT NOT NULL CHECK(epistemic IN
    ('exact_paper','derived_from_graph','illustrative_toy')),
  author_source TEXT NOT NULL CHECK(author_source IN ('tier0','mcp','in_app_llm','user')),
  model TEXT,
  title TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  html_sha256 TEXT,                   -- NULL for JSON-only Tier 1 specs; SHA-256 when HTML is stored on disk
  html_bytes INTEGER,                 -- Byte length of saved on-disk HTML artifact (NULL for JSON-only)
  prompt_note TEXT NOT NULL DEFAULT '',
  source_node_version INTEGER NOT NULL,
  review_state TEXT NOT NULL DEFAULT 'unreviewed'
    CHECK(review_state IN ('unreviewed','verified','flagged')),
  pinned INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS node_viz_entity ON node_visualizations(entity_id, archived);
CREATE INDEX IF NOT EXISTS node_viz_document ON node_visualizations(document_id, archived);
```

### 8.2 On-Disk Packaging, Backups & Standalone Export
Axiom already organizes imported arXiv HTML/TeX files per paper in [math_html.py](../backend/sources/math_html.py#L29-L30) (`<data_dir>/math-sources/<document_id>/`). Saved HTML visualizations mirror that exact per-paper folder convention:

```text
~/Library/Application Support/Axiom/data/
├── knowledge.sqlite                       # node_visualizations metadata + Tier 1 JSON specs
├── documents/
│   └── <document_id>.pdf
├── math-sources/
│   └── <document_id>/                     # existing per-paper arXiv HTML/TeX snapshots
└── visualizations/
    ├── <document_id>/                     # per-paper folder for saved HTML visuals
    │   └── <viz_id>/
    │       └── <sha256>.html              # content-addressed, verified against SQLite
    └── _standalone/                       # fallback for cross-paper manual nodes (document_id IS NULL)
        └── <viz_id>/
            └── <sha256>.html
```

- **SQLite vs. disk split:**
  - **Unsaved previews (Option A):** Live **only in memory** — zero files or directories created under `visualizations/`.
  - **Tier 1 declarative JSON specs:** Stored solely in `node_visualizations.spec_json` (2–20 KB; included automatically in `GET /api/export`). No HTML file is written to disk unless the user saves an HTML artifact or snapshot.
  - **Saved HTML visuals (Tier 2 `mirareru` applets or explicitly saved HTML renders):** Written atomically to `visualizations/<document_id>/<viz_id>/<sha256>.html` (or `_standalone/`), with `html_sha256` and `html_bytes` recorded in `node_visualizations`.
- **File & HTTP serving security:**
  - Strict UUID validation on `<document_id>` and `<viz_id>`, symlink rejection at every directory segment, atomic `mkstemp` + `0o600` + `replace` writes, and SHA-256 verification before reading/serving.
  - Served via `GET /api/visualizations/{viz_id}/html` with `Content-Security-Policy: sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:;` and `X-Content-Type-Options: nosniff` (same isolation model as PDF serving in [documents.py](../backend/api/documents.py#L157-L164)).
- **Shared local KaTeX vs. standalone export:**
  - Inside Axiom's workspace and `<sha256>.html` storage, do not duplicate ~300 KB of KaTeX assets per file; serve/inject Axiom's shared local KaTeX bundle inside the Workbench iframe (100% offline, zero CDN).
  - When the user clicks **Download standalone `.html`** (`GET /api/visualizations/{viz_id}/export`) or **Export paper visuals `.zip`** (`GET /api/documents/{document_id}/visualizations/export.zip`), Axiom builds the standalone bundle **on the fly** by inlining local KaTeX into clean human-readable filenames (`<paper-slug>/<node-name>--<viz-title>.html`) so exported files work offline in any browser without needing Axiom running.
- **Backups & workspace migration:**
  - Extend [backups.py](../backend/workspace/backups.py#L64-L81) (alongside `source_files()`) and [migration.py](../backend/workspace/migration.py) so encrypted Google Drive snapshots (`AXENC1`) and workspace migrations package only active/retained visualization HTML files belonging to `node_visualizations` and verify their SHA-256 digests on restore and migration.

### 8.3 REST API (`backend/api/visualizations.py`)
All routes use Axiom's existing loopback `local_only`, `x-axiom-token` / session+CSRF, and body-size checks; OpenAPI regenerates `api.generated.ts`:

| Method & path | Purpose |
| --- | --- |
| `GET /api/nodes/{entity_id}/visualizations` | Returns `{ saved: [...], previews: [...], tier0_available: bool }` with live `stale` flags |
| `POST /api/nodes/{entity_id}/visualizations/preview` | Validates a `VisualizationSpec` (Gates 1–5) and stores an ephemeral in-memory preview (`preview_id`) |
| `DELETE /api/visualizations/previews/{preview_id}` | Dismisses an unsaved preview |
| `POST /api/nodes/{entity_id}/visualizations` | Saves a validated `VisualizationSpec` — or promotes a `preview_id` — to SQLite `node_visualizations` (and per-paper `visualizations/` if HTML is included) |
| `PATCH /api/visualizations/{viz_id}` | Optimistic-concurrency (`expected_version`) update of spec, slider defaults, notes, `pinned`, or `review_state` |
| `DELETE /api/visualizations/{viz_id}` | Recoverable archive (`archived = 1`, paired with `POST /api/visualizations/{viz_id}/restore`; HTML bytes kept until explicit purge) |
| `GET /api/visualizations/{viz_id}/html` | Verifies SHA-256 and serves saved HTML with strict sandbox CSP + `nosniff` |
| `GET /api/visualizations/{viz_id}/export` | Builds and downloads a self-contained offline `.html` with inlined local KaTeX |
| `GET /api/documents/{document_id}/visualizations/export.zip` | Exports all saved visuals for a paper as a human-readable `.zip` bundle (`<paper-slug>/<node-name>--<viz-title>.html`) |
| `POST /api/nodes/{entity_id}/visualizations/generate` *(optional later)* | In-app LLM generation via [providers.py](../backend/extraction/providers.py) returning an ephemeral preview |

### 8.4 MCP tools (`backend/mcp/tools.py`)
Added alongside the existing 11 graph/document tools (with write tools omitted when `--readonly` / `AXIOM_MCP_READONLY=1`):

1. **`axiom_list_visualizations`** *(read)* — returns saved visuals (`version`, `stale`, `review_state`, `spec_json`, `has_html`) and active ephemeral previews for a node.
2. **`axiom_preview_visualization`** *(preview, ephemeral)* — submits or replaces (`preview_id`) a `VisualizationSpec` in the Workbench preview area; returns exact Gate 1–5 diagnostics on failure.
3. **`axiom_save_visualization`** *(write, explicit)* — either promotes an existing `preview_id` or validates & persists a `VisualizationSpec` directly when the user explicitly requests saving; supports `viz_id` + `expected_version` updates.
4. **`axiom_delete_visualization`** *(write, recoverable)* — archives or restores a saved visualization.

---

## 9. Testing & Evaluation Strategy
- **Shared Math Engine Parity Tests:** Identical fixture corpus run through both `backend/core/math_eval.py` and [plotExpression.ts](../frontend/src/plotExpression.ts) (subscripts, bounded `sum`/`prod`/`int`/`diff`, piecewise, singularities, injection rejections).
- **Validator Gate Tests:** Adversarial specs testing each of the 5 gates (extra fields, missing node/passage IDs, NaN-heavy formulas, bogus stress-test counterexamples, raw `$x$` in SVG text).
- **Option A, Storage & Backup Tests:** Previews stay out of SQLite, `visualizations/`, and `GET /api/export` until promoted; saved HTML files enforce UUID paths, symlink checks, `0o600`, SHA-256 verification, sandbox CSP headers, standalone export inlining, `schema_version = "4.0"`, and encrypted Google Drive backup round-trips.
- **Multi-Domain Rubric** (extending [EVALUATION.md](./EVALUATION.md)): test across quantum/physics (`hensen-2015.pdf`), ML/optimization bounds, applied math/PDEs, and statistics/econometrics.

---

## 10. Phased Build Roadmap

| Increment (`PROJECT/MILESTONES.md`) | Scope | Exit criteria |
| --- | --- | --- |
| **`W-02` (Prerequisite) — Unified SQLite `v4` Migration** | Coordinated `DATABASE_VERSION = 3 → 4` adding `node_visualizations`, per-paper `visualizations/` storage/backups, `paper_reading_state` (`M1`), `paper_notes` (`M2`), `R1` compatibility, and additive anchor/premise-group metadata (`A1`/`A2`) | Clean additive migration with pre-migration snapshot, `schema_version = "4.0"`, OpenAPI regen, and encrypted backup round-trips |
| **`W-05` / Increment 1A — Core Pipeline, `anatomy`, `1d_curve` & `2d_regime_atlas`** | `math_eval.py` + `plotExpression.ts` v2, ephemeral preview store (`Option A`), 5-gate validator, `backend/api/visualizations.py`, 4 MCP visualization tools, docked Workbench with **Save to node** / **Dismiss** and Tier 0 baseline | Works offline for Tier 0; linked MCP agent can preview, self-correct `422`s, and save visuals upon user approval; full test & security suite passes |
| **`W-06` / Increment 1B — `derivation` & `stress_test`** | Step-diff scrubber + Tier 0 Proof Spine tab (reusing `W-01` `argumentProjection`); Assumption Stress-Tester with out-of-domain slider tracks, live guards, and Gate 4 counterexample verification | Counterexamples verified numerically before saving; jump-to-node / jump-to-PDF working from Workbench |
| **`W-07` / Increment 1C — Remaining Declarative Templates, Exports & Optional In-App Generate** | `2d_region`, `complex_domain_color`, `distribution`, `parametric_2d`, `discrete_compare`, `toy_template` (`vector_field_2d`, `matrix_2x2`, `loss_surface_2d`, `state_graph`), standalone/paper-ZIP HTML exports, optional in-app **Explain Visually** button | Zero external CDNs; all templates pass anti-clutter and colorblindness checks |
| **`W-11` / Phase 2 — Optional Tier 2 Sandboxed Applets** *(opt-in)* | Strictly isolated `<iframe sandbox="allow-scripts">` micro-applets with static scanner, local KaTeX injection, per-paper `visualizations/` storage, and backup/migration integration | Security & backup tests verify SHA-256 integrity, zero network/storage/parent access, and clean backup restore |

---

## 11. Open Decisions
1. **Tier 2 scope:** Keep optional Tier 2 sandboxed micro-applets in Phase 2, or restrict Axiom permanently to declarative Tier 0 + Tier 1 (`toy_template` included)?
2. **Start implementation:** Ready to kick off **Increment 1A**, or want to refine any schema/API detail first?
