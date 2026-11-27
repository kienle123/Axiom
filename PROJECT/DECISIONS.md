# Project Decisions & Provenance Ledger

This document records product, architecture, and interaction decisions for Axiom with explicit authorship provenance. Just as Axiom separates immutable source assertions from interpretations, every entry below separates the **user's own observations and decisions** from **agent technical diagnosis** and **implementation status**.

Last updated: 2026-11-27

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
