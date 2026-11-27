# Extraction Algorithm Issues, Failure Modes & Harness Provenance

This document tracks known bugs, structural failure modes, resolved fixes, regression tests, and benchmark baselines for Axiom's offline and model-assisted extraction pipelines. It serves as the evaluation harness ledger and provenance log for future improvements.

Last updated: 2026-11-27 (`main` @ `cpu-structure-v13`, chunker `structural-chunks-v7`, NLP `spacy-rules-v5`, support `offline-meta-v2`).

---

## 1. Harness Rules & Scientific-Honesty Invariants

Every change to extraction, chunking, discourse linking, or scattered-support retrieval MUST preserve all of the following invariants:

1. **Immutable Source Quotes (`passages` & `Anchor.quote`):** Stored passages and quoted anchors remain verbatim substrings of the source document (`validate_provenance`). Search normalization (`search_normalize`) is strictly confined to FTS5 `search_text` and alias/glossary lookup keys.
2. **No Automatic Verification:** All extracted nodes remain `candidate: true` (`review_status: pending`) with `evaluations.scientific_validity = "unknown"`. Automated heuristics never mark assertions or links as verified.
3. **Strict Negative Controls:** Comparison/analogy phrasing (`along the same lines`, `similar to`, `unlike`, `see also`), negated statements (`not`, `never`, `without`, `instead of`), unperformed future experiments (`propose/plan/intend to`, `future experiment/work`), contextual mentions (`discussion after Theorem X`, bare `proof of` without an explicit use verb), reverse proof-goal mentions, and external bracketed citations (`[8]`, `Ref.`, `et al.`) must never create `requires` or `derived_from` edges (`tests/test_cpu_pipeline.py`, `tests/test_scientific_structure.py`, `examples/cpu-audit-cases.json`).
4. **No Retrieval-Created Graph Edges:** Scattered-support bundles (`/api/documents/{id}/analysis/support`) surface multi-hop candidates for human review (or prefill `LinkEditor` via `"Link in graph"`) and never insert graph edges autonomously.

### Status & Severity Taxonomy
- **Open**: Reproduced bug, structural blind spot, or coverage limitation not yet fixed.
- **Mitigated**: Partially handled via diagnostics or scattered-support retrieval, but not directly promoted into the extracted structural graph.
- **Resolved**: Fixed in code with regression tests and verified against benchmark/live outputs.

---

## 2. Open Bugs & Failure Modes

### `EXT-101` — Pre-existing proof–lemma reasoning cycles (`Theorem F.5` / `Theorem F.23`)
- **Severity:** High · **Status:** Open
- **Observed on:** *Exponential quantum advantage in processing massive classical data* (`5a96535a-d365-4a93-8e8a-88818893021f`, 4,214 passages) at `cpu-structure-v12`.
- **Symptom:** `dependency_cycles()` reports 2 reasoning cycles:
  1. `u144` (`Theorem F.5`) -> `u146` (`Proof of Theorem F.5`) -> `u145` (`Lemma F.6`) -> `u174` (`"In particular, we combine Lemma F.6 with Theo..."`)
  2. `u164` (`Theorem F.23`) -> `u166` (`Proof of Theorem F.23`) -> `u165` (`Lemma F.24`) -> `u176` (`"We combine Lemma F.24 with Theorem D.23..."`)
- **Likely cause / investigation target:** Inspect why the `proved_by` / `requires` / `derived_from` chain loops between the main proof, its helper lemma (`Lemma F.6` / `Lemma F.24`), and the `joint_derivation` synthesis node (`u174` / `u176`), and check whether `Lemma F.6` / `Lemma F.24` has an unintended reverse dependency edge or whether a proof boundary merged into an adjacent lemma.
- **Locations:** [backend/offline_pipeline.py](../backend/offline_pipeline.py) (`dependency_cycles`, `joint_derivation`), [backend/chunking.py](../backend/chunking.py).

### `EXT-102` — Missed classical-hardness composition links (`Together with ...`) in live Appendix F text
- **Severity:** High · **Status:** Open
- **Observed on:** Live paper `5a96535a-d365-4a93-8e8a-88818893021f` after `0a8eac6`.
- **Symptom:** Synthetic unit tests pass for `"Together with ... Theorem F.23, this proves ... (Theorem F.21)"`, yet on the live PDF passages:
  - `Theorem F.21` only shows `1` out-edge (`derived_from -> Theorem F.23`), missing `Theorem F.26`.
  - `Theorem F.4` and `Theorem F.22` link to `Theorem F.5` / `Theorem F.23` and `We do so by combining...`, while classical hardness `Together with` wording (`Theorem F.25 -> Theorem F.22`) did not trigger directly.
- **Likely cause / investigation target:** PDF line wrapping, split passage/chunk boundaries between the concluding sentence and the `Together with` sentence, inline math tokens/Unicode symbols inside `[^;]{0,110}` exceeding 110 chars, or the wording variation in the Appendix F PDF text around `Theorem F.21` / `Theorem F.22`.
- **Locations:** [backend/proof_links.py](../backend/proof_links.py) (`_TOGETHER_COMPOSITION`, `implication_links`).

### `EXT-103` — Hard 200-node / 600-edge proposal cap truncates long papers
- **Severity:** High · **Status:** Open
- **Observed on:** Live paper `5a96535a-d365-4a93-8e8a-88818893021f` (`nodes=192` of `200`, `edges=221` of `600`).
- **Symptom:** `add_node()` and `edge()` stop proposing once 200 nodes or 600 edges are reached (`node_cap`, `edge_cap`). On 150+ page monographs or papers with many short equations/lemmas, later appendix theorems and proofs are silently omitted from the graph (though surfaced in `selection_omissions` diagnostics). Furthermore, compact overview truncates initial canvas display to 100 nodes unless `Show all` is toggled.
- **Improvement direction:** Prioritize labeled results, proofs, and nodes participating in main-theorem dependency chains ahead of secondary definitions, displayed equations, or generic paragraph claims before hitting the cap; make caps configurable or hierarchy-aware.
- **Locations:** [backend/offline_pipeline.py](../backend/offline_pipeline.py#L187-L265), [frontend/src/App.tsx](../frontend/src/App.tsx#L238).

### `EXT-104` — Duplicate `proved_by` matches when prose subsections mimic `Proof of Theorem X` headings (`Theorem E.2`)
- **Severity:** Medium · **Status:** Open
- **Observed on:** Live paper `5a96535a-d365-4a93-8e8a-88818893021f`.
- **Symptom:** `Theorem E.2` receives 2 `proved_by` edges:
  - `'Proof of Theorem E.2 Finally, we are ready...'` (subsection header / proof transition)
  - `'Proof of Theorem E.2. Let L be any randomi...'` (actual formal proof body)
- **Root cause:** `HEADING` in [backend/chunking.py](../backend/chunking.py) accepts `\s*(?:[.:—]|$)` after the label, so a short standalone line `"Proof of Theorem E.2"` (without punctuation) flushes into its own stub `proof` unit ahead of the actual `"Proof of Theorem E.2."` block on the next passage.
- **Locations:** [backend/chunking.py](../backend/chunking.py#L13-L209).

### `EXT-105` — Unresolved named-result aliases and implicit hypothesis conditions (`known_missing`)
- **Severity:** Medium · **Status:** Mitigated (surfaced in Gaps via scattered-support bundles, not yet linked as graph edges)
- **Symptom:** Authors frequently invoke results by name (`"by the Kotowski–Virág theorem"`, `"using Holevo bound"`, `"assuming the Anderson transition"`) rather than by number. Structural rules correctly abstain and emit `named_result` / `conditional_statement` diagnostics, leaving the edge absent unless a human links it manually.
- **Evidence:** `examples/cpu-audit-cases.json` (`Proof of lemma 3.8 -> Theorem 3.5`, `Corollary 7.5 -> Conjecture 7.4`); scattered-support bundles retrieve `"Theorem 3.5 (Kotowski–Virág)"` and `"Definition 1.1 (Anderson transition)"` in `tests/test_meta_algorithm.py`, and `"Holevo bound"` alias bridges on the live paper.
- **Locations:** [backend/offline_indices.py](../backend/offline_indices.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py#L491-L501), [examples/cpu-audit-cases.json](../examples/cpu-audit-cases.json#L98-L117).

### `EXT-106` — Strict `problems` flag drops valid co-premises in the same sentence
- **Severity:** Medium · **Status:** Open
- **Symptom:** In [backend/offline_pipeline.py](../backend/offline_pipeline.py#L613-L670), if a sentence cites multiple local results (e.g. `"By Lemma A and Lemma B..."`) and `resolve()` returns `unresolved_reference` or `ambiguous_reference` for `Lemma B`, `problems = True` discards **all** resolved `targets` (including the unambiguous `Lemma A`) for that sentence (`if not targets or problems: continue`).
- **Risk if changed naively:** Relaxing `problems` on multi-ref sentences could change joint co-premise semantics (`"requires"` vs `"derived_from"` with partial inputs), so any fix must ensure partial premises are never misrepresented as sufficient.
- **Locations:** [backend/offline_pipeline.py](../backend/offline_pipeline.py#L612-L671).

### `EXT-107` — Preceding-prose premises & inter-chunk sentence boundaries
- **Severity:** Medium · **Status:** Open
- **Symptom:**
  1. Dependencies stated in prose *before* a theorem or inside an external section without naming the target in the formal `Proof` (e.g. Furstenberg/localization argument ahead of `Theorem 7.2` in [examples/cpu-audit-cases.json](../examples/cpu-audit-cases.json#L105-L110)) are not captured by sentence-local proof rules.
  2. Long units (> 2,400 chars) are split across `retrieval_chunks(..., max_chars=2400)` before running `spaCy` sentence splitting (`split_unit` diagnostic), so a sentence or anaphoric pair straddling a 2,400-char boundary can be split mid-sentence.
- **Locations:** [backend/chunking.py](../backend/chunking.py#L242-L273), [backend/offline_pipeline.py](../backend/offline_pipeline.py#L479-L484).

### `EXT-108` — PDF text-layer math corruption & split display formulas (`math_text_gap`)
- **Severity:** Medium · **Status:** Mitigated (diagnostic only; no formula reconstruction)
- **Symptom:** PyMuPDF PDF extraction drops vector math glyphs, subscripts/superscripts, and inline symbol bounds (e.g., `exp for ...`, fraction bars, `\sqrt` arguments), reducing BM25/MiniLM similarity on symbol-heavy statements and forcing `math_text_gap` / `possibly_incomplete_statement` notices. Importing matching LaTeX source via `backend/source_tex.py` mitigates display math rendering where TeX source is available, but PDF-only papers inherit text-layer loss.
- **Locations:** [backend/parsing.py](../backend/parsing.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py#L203-L240), [backend/source_tex.py](../backend/source_tex.py).

### `EXT-109` — Model-assisted `extract_chunked` reconciliation & scattered-support query caps
- **Severity:** Low · **Status:** Open
- **Symptom:**
  1. For papers > 36k chars routed through `extract_chunked()` ([backend/extraction.py](../backend/extraction.py#L221-L342)), windows (`chunked_extraction_windows`, `max_chars=24000`) use offline skeleton context, so implicit cross-window narrative synthesis can still miss edges across non-adjacent windows if the LLM does not resolve the offline node key.
  2. `review_queries()` in [backend/semantic_retrieval.py](../backend/semantic_retrieval.py#L84-L119) caps queries at `MAX_QUERIES_PER_KIND = 24` (`24` reference gaps + `24` isolated nodes = max `48` queries), so papers with > 24 unresolved references or isolated nodes leave tail queries unsearched by the scattered-support finder.
- **Locations:** [backend/extraction.py](../backend/extraction.py), [backend/semantic_retrieval.py](../backend/semantic_retrieval.py#L28-L119).

### `EXT-110` — External citations (`external_reference`) & thin offline benchmark suite
- **Severity:** Low · **Status:** Open
- **Symptom:**
  1. Intra-paper extraction intentionally drops external citations (`Lemma 1 of [8]`), even when the cited paper is also present in the user's Axiom project workspace (cross-paper linking is planned for Phase 4).
  2. `.venv/bin/python scripts/qa/verify.py benchmark-offline` currently evaluates only `cases=2` synthetic cases with `facet_coverage: 0.5`. Expanding this harness to multi-paper regression fixtures derived from real anonymized paper excerpts will prevent future regressions across CS theory, condensed matter, and experimental PDFs.
- **Locations:** [backend/offline_pipeline.py](../backend/offline_pipeline.py#L71-L79), [scripts/qa/verify.py](../scripts/qa/verify.py).

### `EXT-111` — Remaining unlinked results across long papers (restatements in prose, background external lemmas, unproved claims)
- **Severity:** Medium · **Status:** Open
- **Observed across the 7-paper audit (`cpu-structure-v13`):**
  - Imported background results whose content is cited from prior work (no proof in the paper, or invoked only by alias/prose): e.g. `Lemma E.7`, `E.11`, `E.16`, `E.38` (`massive-data`); `Theorem 3.7`, `C.5`, `D.2` (`dqi-streaming`); `Theorem 3.5`, `4.8`, `6.7`, `7.3` (`quantum-walks`).
  - Results whose proof or informal-formal connection is introduced without matching section/sentence structure (e.g. `Theorem 1`, `Corollary 16`, `Corollary 21`, `Theorem 18`, `Lemma 2` in `squeezing-cv`; `Theorem G.3`, `G.4`, `G.6`, `G.7`, `Corollary 9` in `single-qubit`; `Theorem 3`, `4`, `5` in `squeezed-phase`; `Theorem 1.9` in `dqi-streaming`; `Proposition 2.14`, `Lemma 4.16`, `Proposition 6.5` in `quantum-walks`).
- **Locations:** [backend/proof_links.py](../backend/proof_links.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py).

---

## 3. Resolved Issues & Provenance

| ID | Issue & Resolution | Commit | Key Modules | Regression Tests |
| --- | --- | --- | --- | --- |
| `EXT-001` | **Layout-aware 2-column & short-equation PDF parsing (`pymupdf-layout-v2`):** Fixed cross-column reading order bugs and retained short single-token equation blocks while dropping wide headers/footers. | `9cab2a4` | [backend/parsing.py](../backend/parsing.py) | [tests/test_layout_parsing.py](../tests/test_layout_parsing.py) |
| `EXT-002` | **Offline scattered-support meta-algorithm (Stages 0–5):** Added NFKC/ligature/dash search normalization, alias & glossary indices, syntactic facet decomposition, intra-document PPR graph, greedy submodular MMR coverage, and cycle/guardrail filters. | `64ac7c3` | [backend/offline_indices.py](../backend/offline_indices.py), [backend/doc_graph.py](../backend/doc_graph.py), [backend/semantic_retrieval.py](../backend/semantic_retrieval.py), [backend/analysis_cache.py](../backend/analysis_cache.py) | [tests/test_meta_algorithm.py](../tests/test_meta_algorithm.py) |
| `EXT-003` | **Windowed model extraction & expanded TeX ref recovery:** Added `tex-references-v3` (`\eqref`, `equation` targets, bracketed `[Title]` headers), `chunked_extraction_windows`, `extract_chunked`, JSON schema repair, and `benchmark-offline` CLI. | `d1ff00b` | [backend/source_tex.py](../backend/source_tex.py), [backend/extraction.py](../backend/extraction.py), [scripts/qa/verify.py](../scripts/qa/verify.py) | [tests/test_chunked_extraction.py](../tests/test_chunked_extraction.py) |
| `EXT-004` | **Wired `/analysis/support` into Gaps tab UI:** Auto-loads scattered-support suggestions inside `OfflineAnalysis` by default with bridge paths and cycle warnings. | `6c29869` | [frontend/src/OfflineAnalysis.tsx](../frontend/src/OfflineAnalysis.tsx), [frontend/src/SemanticRetrieval.tsx](../frontend/src/SemanticRetrieval.tsx) | [frontend/src/__tests__/SemanticEvidence.test.tsx](../frontend/src/__tests__/SemanticEvidence.test.tsx) |
| `EXT-005` | **Disconnected main theorems (`Theorem 1`–`9`), plural proofs, & over-broad `_FUTURE_RE` (`\bwill\b`):** Added `formalizations()`, `implication_links()` (direct, anaphoric, `Together with`, QED-resilient), multi-goal `Proof of Theorems X and Y`, tightened `_FUTURE_RE`, and expanded proof premise cues (`via`, `Items ... of`, parenthetical `make use of`, `states/asserts/provides`). Connected **9/9** main theorems on live 144-page paper (`221` edges). | `0a8eac6` | [backend/chunking.py](../backend/chunking.py), [backend/local_nlp.py](../backend/local_nlp.py), [backend/proof_links.py](../backend/proof_links.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_formalization_headers_connect_main_theorems_and_reject_hedges`, `test_implications_anaphora_and_together_with_composition`, `test_plural_proof_heading_and_proof_premise_cues` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-006` | **`/analysis/support` 27x speedup, caching, & `"Link in graph"` action:** Precomputed BM25 inverted postings, deferred span scoring to pooled candidates, batched `decompose_facets_batch`, cached support reports in `support_reports`, and wired `"Link in graph"` to open `LinkEditor`. Cold runtime on 144-page paper dropped `70.9s -> 2.62s` (`0.0015s` warm). | `0a8eac6` | [backend/semantic_retrieval.py](../backend/semantic_retrieval.py), [backend/analysis_cache.py](../backend/analysis_cache.py), [backend/analysis.py](../backend/analysis.py), [frontend/src/App.tsx](../frontend/src/App.tsx) | `test_analysis_support_endpoint` in [tests/test_meta_algorithm.py](../tests/test_meta_algorithm.py); [SemanticEvidence.test.tsx](../frontend/src/__tests__/SemanticEvidence.test.tsx) |
| `EXT-007` | **TOC, RevTeX Roman-section, & algorithm/proof step `SECTION` corruption (`structural-chunks-v7`):** Added `ROMAN_SECTION`, `_is_valid_section_heading()`, sequence-aware appendix scope tracking (stopping TOC lines, `I. INTRODUCTION`, `A.` main subsections, `7 Lift each cell`, `1. For Q...`, `J. We assume...` from breaking proofs or corrupting scopes). | pending commit | [backend/chunking.py](../backend/chunking.py) | `test_toc_revtex_sections_and_proof_steps_preserve_scopes_and_proofs` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-008` | **Inline parenthetical invocation splitting as duplicate nodes:** Prevented `Lemma E.16 (taking m = \|I\|) then implies...` from matching `HEADING` as a second `Lemma E.16` definition. | pending commit | [backend/chunking.py](../backend/chunking.py) | `test_inline_parenthetical_invocation_does_not_duplicate_result_node` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-009` | **Cross-paper informal/reverse-formal headers & prose proofs:** Extended `formalizations()` (`(Informal; see also ...)`, leading `(Theorem 2, ...)`, reverse `(formal version of ...)`), added `appendix_proof_pointers()` and `inline_prose_proofs()` (`"We prove Theorem 1 for the estimator..."`). | pending commit | [backend/proof_links.py](../backend/proof_links.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_informal_reverse_formal_appendix_pointers_and_prose_proofs` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-010` | **`CUE` vs `explicit` verb alignment (`cpu-structure-v13`):** Added `implies/shows/gives/establishes/guarantees/applies/enables/thanks to`, proof-scoped `as in` / `hypotheses of`, and parenthetical specializations before `then implies` (`Lemma E.16 (...) then implies...`). | pending commit | [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_proof_implication_and_hypothesis_cues` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |

---

## 4. Harness Verification Commands & Current Baseline

Run before committing any extraction or retrieval change:

```bash
CI=true npm run format
CI=true npm run lint
npm test
npm run build
.venv/bin/python scripts/qa/verify.py benchmark-offline
```

### Verified Baseline (`cpu-structure-v13`, 2026-11-27)
- **Test suites:** `221` pytest passed · `38` Node tests passed · `9` Vitest tests passed (`5` files).
- **`benchmark-offline` (`cases=2`):**
  - `scattered_support_recall`: `1.0`
  - `facet_coverage`: `0.5`
  - `multi_hop_bridge_recall`: `1.0`
  - `negative_control_specificity`: `1.0`
  - `redundancy_ratio`: `0.2073`
- **Multi-paper live audit across all 7 long library papers (`cpu-structure-v12 -> v13`):**

| Paper | Passages / pp | Edges (`v12 -> v13`) | Isolated Math (`v12 -> v13`) | Cycles (`v12 -> v13`) |
| --- | --- | --- | --- | --- |
| *Exponential quantum advantage in processing massive classical data* (`5a96535a`) | 4,214 / 169 | `221 -> 240` | `8 -> 4` | `2 -> 2` |
| *Decoded quantum interferometry in the streaming model* (`9f81aac0`) | 1,102 / 50 | `47 -> 52` | `7 -> 4` | `0 -> 0` |
| *Exponential quantum advantage for learning signals with a single qubit* (`876c670d`) | 2,680 / 131 | `83 -> 93` | `16 -> 9` | `0 -> 0` |
| *Exponential Quantum Advantage in Stationary Signal Sensing* (`16207b15`) | 748 / 29 | `14 -> 17` | `2 -> 0` | `0 -> 0` |
| *Exponential separation in sensing continuous signals via squeezing* (`902c1127`) | 2,303 / 124 | `76 -> 83` | `5 -> 5` | `0 -> 0` |
| *Super-Exponential Advantage of Squeezed Light in Phase Estimation...* (`97c4cf3b`) | 1,237 / 50 | `11 -> 13` | `4 -> 3` | `0 -> 0` |
| *Exponential speedups for quantum walks...* (`1880209c`) | 1,161 / 66 | `44 -> 53` | `14 -> 9` | `0 -> 0` |
| **Total (7 long papers)** | — | **`496 -> 551` (+55)** | **`56 -> 34` (-39%)** | **`2 -> 2` (+0)** |
