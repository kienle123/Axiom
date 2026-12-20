# Extraction Algorithm Issues, Failure Modes & Harness Provenance

This document tracks known bugs, structural failure modes, resolved fixes, regression tests, and benchmark baselines for Axiom's offline and model-assisted extraction pipelines. It serves as the evaluation harness ledger and provenance log for future improvements.

Last updated: 2026-12-18 (`main` @ `cpu-structure-v14`, chunker `structural-chunks-v8`, indices `offline-indices-v2`, tex `tex-references-v4`, bib `bibliography-v2`, NLP `spacy-rules-v5`, support `offline-meta-v2`, plus `EXT-015` PDF worker isolation and `DSK-001` Electron bundle ad-hoc signing).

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
- **Severity:** High · **Status:** Resolved (`EXT-012`)
- **Observed on:** *Exponential quantum advantage in processing massive classical data* (`5a96535a-d365-4a93-8e8a-88818893021f`, 4,214 passages) at `cpu-structure-v12` (`cycles=2 -> 0` at `cpu-structure-v14`).
- **Resolution:** Flushed `MATH` units on roadmap/synthesis lead-ins (`"In particular,|We combine |We specialize ..."`), extended `_SYNTHESIS` in `proof_links.py` to support `combine X with Y ... to prove Z`, and blocked `to prove|derive|obtain|establish$` in `explicit` so synthesis outputs never become backward premises of input lemmas.

### `EXT-102` — Missed classical-hardness composition links (`Together with ...`) in live Appendix F text
- **Severity:** High · **Status:** Resolved (`EXT-012`)
- **Resolution:** Extended `_COMPLETES_PROOF` to also match `"proving <Result>"` and switched `retrieval_chunks` to sentence-boundary splitting (`EXT-107`). Both `Theorem F.21` (`F.23, F.26`) and `Theorem F.22` (`F.23, F.25`) now resolve cleanly on live paper `5a96535a`.

### `EXT-103` — Hard 200-node / 600-edge proposal cap truncates long papers
- **Severity:** High · **Status:** Mitigated (`EXT-012`; node prioritization landed, compact overview display cap retained)
- **Resolution & Remaining Scope:** `offline_pipeline.py` now creates primary `(*MATH, conjecture, proof, derivation, experiment)` nodes in Pass 1 before spending remaining budget up to 200 on `definition`/`assumption` nodes, preventing tail appendix theorems from being squeezed out by notation definitions. The 200-node / 600-edge hard bounds and initial 100-node UI overview slice remain in place.
- **Locations:** [backend/offline_pipeline.py](../backend/offline_pipeline.py), [frontend/src/App.tsx](../frontend/src/App.tsx#L238).

### `EXT-104` — Duplicate `proved_by` matches when prose subsections mimic `Proof of Theorem X` headings (`Theorem E.2`)
- **Severity:** Medium · **Status:** Resolved (`EXT-012`)
- **Resolution:** `structural_units()` downgrades short incomplete stub proofs (`len < 180`, no QED) followed within 2 non-section units by a formal proof for the same `(goal_kind, goal)` back to `paragraph`. `Theorem E.2` now has a single formal `proved_by` edge.

### `EXT-105` — Unresolved named-result aliases and implicit hypothesis conditions (`known_missing`)
- **Severity:** Medium · **Status:** Mitigated (`EXT-013`; unique header aliases promoted to inferred `requires` edges, unindexed appositives remain in Gaps)
- **Resolution & Remaining Scope:** `build_alias_index()` cleans inline citations (`[45]`) and tags parenthetical header titles (`from_header=True`), and `offline_pipeline.py` promotes unambiguous unique local aliases in proof/derivation sentences (`CUE`) or explicit conditional clauses (`Assuming|Under`) as `inferred=True` `requires` edges (yielding **26** verified alias edges across the 7 live papers, linking `Conjecture 7.4`, `Theorem 4.8`, `Subadditivity of diamond distance`, `Quantum oracle sketching`, `Simplified access model`, etc.). Ambiguous titles and appositive-only phrases still abstain and surface in **Gaps**.

### `EXT-106` — Strict `problems` flag drops valid co-premises in the same sentence
- **Severity:** Medium · **Status:** Open
- **Symptom:** In [backend/offline_pipeline.py](../backend/offline_pipeline.py), if a sentence cites multiple local results (e.g. `"By Lemma A and Lemma B..."`) and `resolve()` returns `unresolved_reference` or `ambiguous_reference` for `Lemma B`, `problems = True` discards **all** resolved `targets` (including the unambiguous `Lemma A`) for that sentence (`if not targets or problems: continue`).
- **Risk if changed naively:** Relaxing `problems` on multi-ref sentences could change joint co-premise semantics (`"requires"` vs `"derived_from"` with partial inputs), so any fix must ensure partial premises are never misrepresented as sufficient.
- **Locations:** [backend/offline_pipeline.py](../backend/offline_pipeline.py).

### `EXT-107` — Preceding-prose premises & inter-chunk sentence boundaries
- **Severity:** Medium · **Status:** Partially Resolved (`EXT-012`; sentence-boundary chunking landed, pre-theorem prose open)
- **Resolution & Remaining Scope:** `retrieval_chunks()` (`structural-chunks-v8`) now splits at sentence boundaries `[.!?]\s+(?=[A-Z0-9(\[])` before falling back to whitespace (`max_chars=2400`). Non-theorem prose arguments ahead of an unlinked formal proof remain out of scope for sentence-local rules unless handled via `.tex` environments or LLM gap filling.

### `EXT-108` — PDF text-layer math corruption & split display formulas (`math_text_gap`)
- **Severity:** Medium · **Status:** Mitigated (`EXT-011`; first-class `.tex` structural extraction mitigates when arXiv TeX is imported)
- **Resolution & Remaining Scope:** When an arXiv paper's TeX source is imported ([backend/source_tex.py](../backend/source_tex.py), `tex-references-v4`), `add_tex_edges()` now uses normalized-title fallback matching, `\begin{proof}[...]` `proved_by` matching, header `\ref`/`\cref` `derived_from` links, and environment-level `\ref`/`\cref`/`\eqref` premise extraction even when PDF math symbols are corrupted. PDF-only papers without TeX source still inherit text-layer loss.

### `EXT-109` — Model-assisted `extract_chunked` reconciliation & scattered-support query caps
- **Severity:** Low · **Status:** Open
- **Symptom:**
  1. For papers > 36k chars routed through `extract_chunked()` ([backend/extraction.py](../backend/extraction.py#L221-L342)), windows (`chunked_extraction_windows`, `max_chars=24000`) use offline skeleton context, so implicit cross-window narrative synthesis can still miss edges across non-adjacent windows if the LLM does not resolve the offline node key.
  2. `review_queries()` in [backend/semantic_retrieval.py](../backend/semantic_retrieval.py#L84-L119) caps queries at `MAX_QUERIES_PER_KIND = 24` (`24` reference gaps + `24` isolated nodes = max `48` queries), so papers with > 24 unresolved references or isolated nodes leave tail queries unsearched by the scattered-support finder.
- **Locations:** [backend/extraction.py](../backend/extraction.py), [backend/semantic_retrieval.py](../backend/semantic_retrieval.py#L28-L119).

### `EXT-110` — External citations (`external_reference`) & thin offline benchmark suite
- **Severity:** Low · **Status:** Mitigated (`EXT-014`; offline cross-paper citation discovery & opt-in pending proposals implemented; `benchmark-offline` corpus still small)
- **Resolution & Remaining Scope:** [backend/citations.py](../backend/citations.py) (`bibliography-v2`) indexes alphanumeric (`[KRZSW23]`) and numeric bibliography keys, and [backend/cross_paper.py](../backend/cross_paper.py) exposes `GET`/`POST /api/documents/{document_id}/cross-paper-links` matching external result citations (`[KRZSW23, Theorem 3.8]`, `Lemma 2 of [8]`) against other workspace papers via `user_linked`, arXiv base ID, DOI, or exact title. `.venv/bin/python scripts/qa/verify.py benchmark-offline` still covers only `cases=2` synthetic cases.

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
| `EXT-007` | **TOC, RevTeX Roman-section, & algorithm/proof step `SECTION` corruption (`structural-chunks-v7`):** Added `ROMAN_SECTION`, `_is_valid_section_heading()`, sequence-aware appendix scope tracking (stopping TOC lines, `I. INTRODUCTION`, `A.` main subsections, `7 Lift each cell`, `1. For Q...`, `J. We assume...` from breaking proofs or corrupting scopes). | `75ade75` | [backend/chunking.py](../backend/chunking.py) | `test_toc_revtex_sections_and_proof_steps_preserve_scopes_and_proofs` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-008` | **Inline parenthetical invocation splitting as duplicate nodes:** Prevented `Lemma E.16 (taking m = \|I\|) then implies...` from matching `HEADING` as a second `Lemma E.16` definition. | `75ade75` | [backend/chunking.py](../backend/chunking.py) | `test_inline_parenthetical_invocation_does_not_duplicate_result_node` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-009` | **Cross-paper informal/reverse-formal headers & prose proofs:** Extended `formalizations()` (`(Informal; see also ...)`, leading `(Theorem 2, ...)`, reverse `(formal version of ...)`), added `appendix_proof_pointers()` and `inline_prose_proofs()` (`"We prove Theorem 1 for the estimator..."`). | `75ade75` | [backend/proof_links.py](../backend/proof_links.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_informal_reverse_formal_appendix_pointers_and_prose_proofs` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-010` | **`CUE` vs `explicit` verb alignment (`cpu-structure-v13`):** Added `implies/shows/gives/establishes/guarantees/applies/enables/thanks to`, proof-scoped `as in` / `hypotheses of`, and parenthetical specializations before `then implies` (`Lemma E.16 (...) then implies...`). | `75ade75` | [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_proof_implication_and_hypothesis_cues` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-011` | **First-class `.tex` structural extraction (`tex-references-v4`):** Parsed multi-key `\cref{a,b}`, `\begin{proof}[...]` `proved_by`, `[...]` `header_links`, environment-level premise sets, normalized-title fallback matching, and tightened `EXCLUDE` (dropping bare `\bwill\b`). | pending commit | [backend/source_tex.py](../backend/source_tex.py) | `test_first_class_tex_parses_header_links_multiref_proofs_and_will_future` in [tests/test_source_tex.py](../tests/test_source_tex.py) |
| `EXT-012` | **Cycle elimination (`2 -> 0`), `Together with` recovery (`F.21`, `F.22`), stub proof dedup (`E.2`), node-cap prioritization, & sentence chunking (`cpu-structure-v14`, `structural-chunks-v8`):** Flushed post-`MATH` roadmaps, extended `_SYNTHESIS` + `_COMPLETES_PROOF` (`proving`), guarded `to prove$` prefixes, prioritized `MATH`/proof nodes before definitions at 200-node cap, and split chunks on sentence boundaries. | pending commit | [backend/chunking.py](../backend/chunking.py), [backend/proof_links.py](../backend/proof_links.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_synthesis_combination_roadmap_avoids_proof_lemma_cycle`, `test_stub_proof_heading_deduplication_sentence_chunks_and_proving_composition`, `test_math_results_prioritized_over_definitions_near_node_cap` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-013` | **Unambiguous local named-result alias promotion (`offline-indices-v2`):** Stripped bracketed citations from header titles (`[45]`) and inferred `requires` edges in `CUE`/conditional contexts when a header title uniquely identifies a single local statement (`26` alias edges across the 7 live papers). | pending commit | [backend/offline_indices.py](../backend/offline_indices.py), [backend/offline_pipeline.py](../backend/offline_pipeline.py) | `test_conditional_hypothesis_stays_unproved_and_condition_excludes_conclusion`, `test_unique_alias_promoted_and_ambiguous_or_negated_alias_abstain` in [tests/test_cpu_pipeline.py](../tests/test_cpu_pipeline.py) |
| `EXT-014` | **Offline cross-paper citation & result linking (`bibliography-v2`):** Indexed alphanumeric `[KRZSW23]` keys and added read-only discovery + opt-in pending edge proposals (`GET`/`POST /api/documents/{id}/cross-paper-links`) matching arXiv ID, DOI, title, and user links. | pending commit | [backend/citations.py](../backend/citations.py), [backend/cross_paper.py](../backend/cross_paper.py) | [tests/test_cross_paper.py](../tests/test_cross_paper.py) |
| `EXT-015` | **Isolated PDF worker stdout contamination by MuPDF C diagnostics:** PyMuPDF wrote non-fatal `MuPDF error: ...` lines directly to C `stdout` (`fd 1`) while parsing certain PDFs, corrupting worker JSON/PNG output and causing `POST /api/documents` to fail with HTTP 422 (`Expecting value: line 1 column 1 (char 0)`). Reserved `fd 1` via `os.dup(1)` + `os.dup2(2, 1)` for protocol bytes only, silenced MuPDF error/warning display, scanned `stderr` lines in reverse for `VALUE_ERROR:`, and wrapped JSON decoding in `_decode_worker_json()`. | pending commit | [backend/core/pdf_worker.py](../backend/core/pdf_worker.py) | `test_m2_pdf_worker_isolates_mupdf_stdout_noise` in [tests/test_security.py](../tests/test_security.py) |
| `DSK-001` | **Invalid macOS signature on `electron-builder` unpacked bundle (`identity: null`):** Setting `mac.identity: null` skipped re-signing after rewriting `Info.plist` and icons, leaving the upstream Electron binary with a stale signature (`code has no resources but signature indicates they must be present`) that failed `codesign --verify --deep --strict`. Added `sign_bundle()` (`codesign --force --deep --sign -` + strict verify via `install_desktop.py --sign-only`) at the end of `npm run desktop:build`. | pending commit | [scripts/macos/install_desktop.py](../scripts/macos/install_desktop.py), [package.json](../package.json) | `npm run desktop:build` + `/usr/bin/codesign --verify --deep --strict output/desktop/mac-arm64/Axiom.app` |

---

## 4. Harness Verification Commands & Current Baseline

Run before committing any extraction or retrieval change:

```bash
npm run codegen:types
CI=true npm run format
CI=true npm run lint
npm test
npm run build
.venv/bin/python scripts/qa/verify.py benchmark-offline
```

### Verified Baseline (`cpu-structure-v14`, 2026-11-27)
- **Test suites:** `228` pytest passed · `38` Node tests passed · `9` Vitest tests passed (`5` files).
- **`benchmark-offline` (`cases=2`):**
  - `scattered_support_recall`: `1.0`
  - `facet_coverage`: `0.5`
  - `multi_hop_bridge_recall`: `1.0`
  - `negative_control_specificity`: `1.0`
  - `redundancy_ratio`: `0.2073`
- **Multi-paper live audit across all 7 long library papers (`cpu-structure-v12 -> v13 -> v14`):**

| Paper | Passages / pp | Edges (`v12 -> v13 -> v14`) | Isolated Math (`v12 -> v13 -> v14`) | Alias Edges | Cycles (`v12 -> v14`) |
| --- | --- | --- | --- | --- | --- |
| *Exponential quantum advantage in processing massive classical data* (`5a96535a`) | 4,214 / 169 | `221 -> 240 -> 259` | `8 -> 4 -> 4` | `15` | `2 -> 0` |
| *Decoded quantum interferometry in the streaming model* (`9f81aac0`) | 1,102 / 50 | `47 -> 52 -> 53` | `7 -> 4 -> 4` | `1` | `0 -> 0` |
| *Exponential quantum advantage for learning signals with a single qubit* (`876c670d`) | 2,680 / 131 | `83 -> 93 -> 95` | `16 -> 9 -> 10` | `3` | `0 -> 0` |
| *Exponential Quantum Advantage in Stationary Signal Sensing* (`16207b15`) | 748 / 29 | `14 -> 17 -> 17` | `2 -> 0 -> 0` | `0` | `0 -> 0` |
| *Exponential separation in sensing continuous signals via squeezing* (`902c1127`) | 2,303 / 124 | `76 -> 83 -> 87` | `5 -> 5 -> 6` | `5` | `0 -> 0` |
| *Super-Exponential Advantage of Squeezed Light in Phase Estimation...* (`97c4cf3b`) | 1,237 / 50 | `11 -> 13 -> 13` | `4 -> 3 -> 3` | `0` | `0 -> 0` |
| *Exponential speedups for quantum walks...* (`1880209c`) | 1,161 / 66 | `44 -> 53 -> 55` | `14 -> 9 -> 6` | `2` | `0 -> 0` |
| **Total (7 long papers)** | — | **`496 -> 551 -> 579` (+83)** | **`56 -> 34 -> 33`** | **`26`** | **`2 -> 0`** |
