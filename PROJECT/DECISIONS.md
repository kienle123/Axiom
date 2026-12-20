# Project Decisions & Provenance Ledger

This document records product, architecture, and interaction decisions for Axiom with explicit authorship provenance. Just as Axiom separates immutable source assertions from interpretations, every entry below separates the **user's own observations and decisions** from **agent technical diagnosis** and **implementation status**.

Last updated: 2026-12-18

---

## 1. Decision Provenance Rules

1. **Authorship Attribution:** Every decision entry explicitly records `Decided by` (`User (project owner)` vs. joint/deferred) alongside direct provenance of what the user observed, requested, or approved.
2. **Separation of Observations, Diagnosis, and Open Choices:** User-stated requirements (`User Observations`) are never conflated with agent code diagnosis (`Technical Diagnosis`) or unresolved sub-options (`Open Sub-Choices`).
3. **Respect for Axiom Invariants:** Visual, ranking, or UX decisions must never invent scientific importance scores, hide unreviewed/candidate status, or auto-promote dependencies (`PROJECT/ISSUES.md` §1).
4. **Status Lifecycle:** `Proposed` → `Accepted (Pending Implementation)` → `Implemented` (with commit/module provenance) or `Superseded`.

---

## 2. Decision Index

| ID | Title | Decided By | Date | Status | Key Modules |
| --- | --- | --- | --- | --- | --- |
| `DEC-001` | Cluster-gravity graph navigation & objective visual hierarchy for major results | User (project owner) | 2026-11-27 | Implemented | [frontend/src/clusterLayout.ts](../frontend/src/clusterLayout.ts), [frontend/src/ClusterCanvas.tsx](../frontend/src/ClusterCanvas.tsx), [frontend/src/KnowledgeGraph.tsx](../frontend/src/KnowledgeGraph.tsx), [frontend/src/App.tsx](../frontend/src/App.tsx), [frontend/src/style.css](../frontend/src/style.css) |
| `DEC-002` | 3-tab paper shell (`Graph \| Read \| Review`), existing sidebars, and contextual `Paper Brief` right rail | User (project owner) | 2026-12-16 | Implemented | [frontend/src/App.tsx](../frontend/src/App.tsx), [frontend/src/components/GraphToolbar.tsx](../frontend/src/components/GraphToolbar.tsx), [frontend/src/components/PaperBrief.tsx](../frontend/src/components/PaperBrief.tsx), [frontend/src/argumentProjection.ts](../frontend/src/argumentProjection.ts), [frontend/src/Inspector.tsx](../frontend/src/Inspector.tsx), [frontend/src/KnowledgeGraph.tsx](../frontend/src/KnowledgeGraph.tsx), [frontend/src/style.css](../frontend/src/style.css) |
| `DEC-003` | Hardened Electron desktop shell reusing LaunchAgent + standard macOS window lifecycle | User (project owner) | 2026-12-18 | Implemented | [electron/main.mjs](../electron/main.mjs), [electron/security.mjs](../electron/security.mjs), [electron/backend.mjs](../electron/backend.mjs), [electron/menu.mjs](../electron/menu.mjs), [electron/preload.cjs](../electron/preload.cjs), [electron-builder.yml](../electron-builder.yml), [scripts/macos/install_desktop.py](../scripts/macos/install_desktop.py) |

---

## 3. Decision Log

### `DEC-001` — Cluster-Gravity Graph Navigation & Objective Visual Hierarchy for Major Results

- **Date:** 2026-11-27
- **Decided by:** User (project owner)
- **Status:** Implemented
- **Related Files:** [frontend/src/clusterLayout.ts](../frontend/src/clusterLayout.ts), [frontend/src/ClusterCanvas.tsx](../frontend/src/ClusterCanvas.tsx), [frontend/src/KnowledgeGraph.tsx](../frontend/src/KnowledgeGraph.tsx), [frontend/src/compactGraph.ts](../frontend/src/compactGraph.ts), [frontend/src/App.tsx](../frontend/src/App.tsx), [frontend/src/style.css](../frontend/src/style.css)

#### User Observations & Explicit Direction (Direct Provenance)
1. **Interaction & Spatial Navigation:** Current knowledge graphs lack the fluid feel of Obsidian graphs when dragging nodes around or inspecting a node; a geometrically clustered layout is easier to navigate than the current layout.
2. **Visual Hierarchy:** Nodes look too uniform, making big results hard to spot; major claims/headline results should be visually larger and stand out clearly.
3. **Direction Approved:** User selected **cluster gravity** ("Cluster gravity sounds good") and asked to record this decision in `PROJECT/DECISIONS.md` with provenance before proceeding to implementation and remaining design choices.

#### Technical Diagnosis (Agent Analysis)
- In [frontend/src/compactGraph.ts](../frontend/src/compactGraph.ts), Compact mode places every connected node on a rigid grid (`COMPACT_COLUMN = 176`, `COMPACT_ROW = 88`) with orthogonal Manhattan wires (`compactEdgePath`), and hardcodes every node marker to `MARKER_DIAMETER = 28` regardless of role or graph degree.
- In [frontend/src/KnowledgeGraph.tsx](../frontend/src/KnowledgeGraph.tsx):
  - Clicking a node triggers `instance.fitView({ nodes: [{ id: selected }], minZoom: 0.8, maxZoom: 1, duration: 200 })`, yanking the viewport camera away from the user's cluster context on every inspection.
  - Moving hover sets `hoveredId`, which is in the dependency array of `baseNodes` and `baseEdges`, causing full node/edge array recomputation across the graph on hover.
  - Dragging a node moves only that node statically without elastic spring response on neighboring nodes, and edge relationship labels remain stamped across all wires even when zoomed out.

#### Decision
1. **Adopt cluster-gravity (force-directed) layout for Compact graph exploration:**
   - Replace the rigid grid-only default with force-directed cluster physics, elastic neighbor pull on drag, neighborhood spotlighting on hover/selection, and a steady camera when clicking nodes to inspect them (optionally retaining a `Cluster | Columns` switch in the canvas dock).
2. **Adopt objective visual hierarchy for nodes (no invented importance):**
   - Scale marker radius, ring halo/contrast, and semantic-zoom label visibility strictly from **recorded node role** (major results such as `theorem`, `proposition`, `experimental_claim`, `hypothesis` > intermediate results such as `lemma`, `corollary`, `claim`, `experiment`, `derivation` > scaffolding such as `proof`, `concept`, `assumption`, `model`, `method`, `mathematical_relation`) and **recorded graph topology** (degree / prerequisite depth).
3. **Reduce edge visual noise while preserving provenance channels:**
   - Reveal edge relationship labels on hover or selection rather than permanently cluttering zoomed-out clusters, while preserving edge `origin` visual distinction (`Extract` vs. `Gaps support`).

#### Locked Sub-Choices (Decided by User, 2026-11-27)
1. **Renderer:** Dedicated 60fps HTML5 `<canvas>` renderer ([frontend/src/ClusterCanvas.tsx](../frontend/src/ClusterCanvas.tsx)) for cluster modes (`Flow` / `Hub`), keeping ReactFlow available for `Grid` and detailed `Cards` views.
2. **Gravity variant by paper kind:**
   - **Flow-biased cluster (`Flow`):** Default for theory/proof/derivation papers — organic clusters with a gentle upstream-to-downstream dependency bias.
   - **Topic hub (`Hub`):** Default for experimental and mixed papers — radial component clusters anchored around central `experimental_claim` / `experiment` / `hypothesis` hubs without forced left-to-right lean.
3. **Interactive physics tuning & radial wrapping (User follow-up, 2026-11-27):**
   - Expose Obsidian-style live sliders (`Node separation`, `Link length`, `Center gravity`, `Flow bias`) directly on the cluster canvas with airier default spacing.
   - Remove rigid isolated-node shelves/lanes so isolated nodes and short islands wrap smoothly around the main graph via universal radial gravity + repulsion.

---

### `DEC-002` — 3-Tab Paper Shell (`Graph | Read | Review`), Existing Sidebars, and Contextual `Paper Brief` Right Rail

- **Date:** 2026-12-16
- **Decided by:** User (project owner)
- **Status:** Implemented (`W-01`, pending commit)
- **Related Files:** [frontend/src/App.tsx](../frontend/src/App.tsx), [frontend/src/components/GraphToolbar.tsx](../frontend/src/components/GraphToolbar.tsx), [frontend/src/components/PaperBrief.tsx](../frontend/src/components/PaperBrief.tsx), [frontend/src/argumentProjection.ts](../frontend/src/argumentProjection.ts), [frontend/src/Inspector.tsx](../frontend/src/Inspector.tsx), [frontend/src/KnowledgeGraph.tsx](../frontend/src/KnowledgeGraph.tsx), [frontend/src/style.css](../frontend/src/style.css)

#### User Observations & Explicit Direction (Direct Provenance)
1. **Minimize Navigation Overhead:** After testing an interactive 5-destination mockup (`Argument | Read | Explore | Notes | Review`), the user noted that 5 tabs created excessive navigation overhead and sidelined the `DEC-001` cluster-gravity graph.
2. **Preserve Existing Sidebars:** Axiom already provides a collapsible `WorkspaceSidebar`, `PaperOutline`, and right `Inspector` rail that should be preserved rather than replaced.
3. **No PDF Region Box Tool:** The user rejected manual PDF region-box cropping because Axiom's Graph already highlights neighboring connections cleanly.
4. **Endorse `Paper Brief` Right Rail:** The user highlighted **Paper Brief** (default right-rail state when no node is selected) as genuinely helpful for both recall and structured future integration when asking an MCP/RAG agent to help understand a paper.
5. **Approved Shell (`3 tabs + Paper Brief`):** User selected **3 tabs (`Graph | Read | Review`)** (`Gaps` folded inside `Graph`; `Review` retained for non-blocking bulk 30+ triage) after reviewing three interactive HTML mockups.

#### Decision
1. **3 Primary Paper Tabs:** Top bar exposes **`Graph`** (default landing after extraction), **`Read`** (full-width PDF reader with clean passage highlights and **Back to Graph**), and **`Review`** (non-blocking bulk `R1` triage). `Gaps` (`OfflineAnalysis`) toggles cleanly inside `Graph` rather than occupying a top-level tab.
2. **Default `Paper Brief` Right Rail:** When no node is selected, the right contextual rail renders **`Paper Brief`** (headline results, flagged/unlinked counts, local takeaway/question scratch notes, and structured MCP context JSON), switching cleanly to upgraded **`Inspector`** (`1 prerequisite · N relationships`, `"Why does this follow?"`, `"No connection recorded"`) on node selection and docked **Visualization Workbench** in `W-05`.
3. **Responsive `1280 × 720` Pane Coordinator:** Auto-collapse `WorkspaceSidebar` first on tighter viewports (`<= 1360px`), and temporarily hide `PaperOutline` when `Split PDF` (or wide Workbench) opens alongside the right rail, restoring it automatically on close.

---

### `DEC-003` — Hardened Electron Desktop Shell Reusing LaunchAgent & Standard macOS Lifecycle

- **Date:** 2026-12-18
- **Decided by:** User (project owner)
- **Status:** Implemented (`W-Desktop`, pending commit)
- **Related Files:** [electron/main.mjs](../electron/main.mjs), [electron/security.mjs](../electron/security.mjs), [electron/backend.mjs](../electron/backend.mjs), [electron/menu.mjs](../electron/menu.mjs), [electron/preload.cjs](../electron/preload.cjs), [electron-builder.yml](../electron-builder.yml), [scripts/macos/build_desktop_icon.py](../scripts/macos/build_desktop_icon.py), [scripts/macos/install_desktop.py](../scripts/macos/install_desktop.py), [tests/electron-security.test.mjs](../tests/electron-security.test.mjs)

#### User Requirements & Explicit Choices (Direct Provenance)
1. **Desktop Execution:** Convert Axiom into an Electron desktop application so it runs natively on desktop instead of bouncing from [Launcher.m](../scripts/macos/Launcher.m) into the user's web browser.
2. **Backend Lifecycle:** User selected **reusing the installed macOS LaunchAgent** (`axiomctl start --with-auth`, with local `.venv/bin/python -m backend.run` fallback in dev or non-service environments) so `M7` MCP tooling, Keychain secrets, macOS Seatbelt PDF isolation, and single-writer workspace locks stay intact.
3. **Packaging Scope:** User selected adding **both `desktop:dev` and `desktop:build`** (packaging an unpacked macOS `Axiom.app` under `output/desktop/` via `electron-builder`) with an **opt-in installer** ([install_desktop.py](../scripts/macos/install_desktop.py)), leaving `/Applications/Axiom.app` untouched until explicitly requested.
4. **Window Lifecycle:** User selected **standard macOS app behavior** (`Cmd+W` closes the window while Axiom stays in the Dock and reopens on click; `Cmd+Q` quits Electron while leaving the background LaunchAgent running for MCP).

#### Technical Design & Security Posture
- **Preserve Loopback Security Middleware Unchanged:** Loading the authenticated single-use `#axiom_token` URL (`http://127.0.0.1:<port>/#axiom_token=...`) directly in a hardened Electron `BrowserWindow` satisfies [security.py](../backend/api/security.py) (`Host`/`Origin`/`Sec-Fetch-Site`, `HttpOnly` signed session cookie, `axiom_csrf`, CSP) with zero bypasses and zero weakening of CORS or `local_only`.
- **Sandboxed Renderer & Strict Navigation Containment:** [security.mjs](../electron/security.mjs) and [preload.cjs](../electron/preload.cjs) enforce `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, `webSecurity: true`, `webviewTag: false`, direct loopback proxy (`mode: 'direct'`), strict `will-navigate`/`will-redirect`/`will-download` origin containment, allowlisted child windows (`?view=visualize` and `/api/documents/*/pdf`), safe external link delegation (`https:`, non-loopback `http:`, `zotero:`), and token redaction in error dialogs.
