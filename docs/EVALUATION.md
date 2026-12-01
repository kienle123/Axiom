# MVP acceptance criteria and evidence

This milestone measures engineering correctness of a scientifically inspectable workflow. It does **not** establish scientific extraction accuracy.

## Persistent local-service milestone

`tests/test_local_service.py` covers migration of a real imported/extracted/reviewed workspace, original and copied PDF hashes, all seven table counts, committed WAL records, repeat migration without overwriting newer data, missing PDFs, destination conflicts, symlink refusal, private paths/configuration, no side effects on API import, exclusive process ownership, interrupted-run recovery, schema downgrade refusal, repeat installation and configuration rollback. LaunchAgent serialization and shell launcher syntax are checked without modifying the actual macOS service in unit tests.

Live installation verification separately checks `launchctl` registration, the installed process's HTTP health and data path, preserved record counts, log creation, and restart to a different healthy process ID. Login startup is declared through the actual registered LaunchAgent; a full logout/reboot is not performed during installation.

Result on 2026-11-15: all 38 tests and the production build passed. The actual LaunchAgent installed and returned healthy. A graceful restart changed PID 97563 to 99079 with all seven table counts unchanged. Both referenced PDFs passed hash verification, private logs were created, and launchd stderr was empty. The original workspace was retained. See `output/local-service-verification.json`; automatic backups remain a separate milestone.

## Measurable prototype criteria

| Criterion | Required result | Evidence |
| --- | --- | --- |
| Real PDF ingestion | Import the representative eight-page physics PDF without modifying its bytes | Deterministic PDF import, hash deduplication, byte equality and page-render tests |
| Source grounding | Every extracted node has at least one actual passage ID and copied quote | Candidate-source integration test; fabricated quote rolls back the entire batch |
| Candidate isolation | Extraction writes no accepted scientific nodes | SQL table-count assertions before review; only structural source exists |
| Explicit unknowns | Every extracted scientific assessment starts unknown | Schema and candidate tests; non-unknown model assessments rejected |
| Human correction | Correct canonical text without overwriting the original source | Acceptance-with-correction and subsequent edit tests check all snapshots |
| Concurrency | Stale review/edit version produces HTTP 409 | Duplicate acceptance and stale edit integration tests |
| Rejection durability | Rejected proposal leaves the visible graph and remains in export/history | Rejection test |
| Persistence | Reopening the same SQLite workspace preserves records and status | Reopen integration test |
| Relationship integrity | No dangling accepted endpoints, duplicate typed edges, or self-links | Edge creation and proposal acceptance tests; endpoints must be accepted first |
| Failure behavior | Invalid or malformed model output creates a failed run and zero partial additions | Mock compatible-HTTP malformed-output test and fabricated-anchor test |
| Provider isolation | Keys are absent from exported configuration; transmission requires consent | Model boundary test; no-consent request is rejected before a run starts |
| Portable export | All thirteen tables and run artifacts export with schema version and PDF exclusion notice | Persistence/export integration test |
| Interactive review | Select a graph node, open its PDF block, correct/review, and inspect history | Manual browser QA; see current state |
| Frontend correctness | TypeScript type check and production bundle succeed | `npm run build` |

Run `npm test` for deterministic integration checks. The suite includes mocked HTTP provider success and failure; no paid or external model integration is part of that command. The included PDF is a fixed engineering fixture, not a gold-standard scientific annotation set.

## Scientific evaluation still required

The following metrics are **not measured** yet: atomic-claim recall, extraction fidelity against expert annotations, assumption preservation, equation accuracy, relationship precision, semantic entity resolution, false contradiction rate, review time, and usefulness of generated connections. The app does not display fabricated scientific confidence or benchmark scores.

Before extending extraction, create a small expert-annotated corpus spanning:

- Approximation regimes and missing assumptions.
- Noncommuting operators and scoped notation.
- Experimental selection, uncertainty and negative findings.
- Conflicting definitions across papers.
- Multi-premise derivations.
- Supplementary material dependencies and difficult PDF equations.

Use separate rubrics for source fidelity, evidence adequacy and physical/mathematical validity. Freeze parser version, extraction prompt, schema and model settings for each run. Report precision/recall separately by node/edge type and uncertainty; compare review effort against reading directly. Do not claim reliability from graph size or source-match rate.

Suggested next acceptance gate: on a researcher-approved annotation set, measure source-fidelity and assumption-preservation errors before setting target thresholds. Thresholds require human scientific judgment; this prototype deliberately does not invent them.

## Projects and citations milestone — 2026-11-15

All 56 deterministic tests and the production frontend build pass. Added coverage checks shared-paper membership with a single PDF/graph, project isolation, optimistic edits, persistent positions, connection archive/restore, remove/re-add preservation, source-anchored bibliography parsing, duplicate reference labels, source-only identifiers, user-selected citation links, schema-1 migration preserving scientific records, full schema-2 exports, shutdown-lock release timing, and failed service activation restoring the prior schema and service configuration.

Browser QA used a separate temporary data directory: created a project, added two real PDFs and an idea, saved labeled paper/idea and paper/paper connections, dragged a card, and verified positions and connections after reload. Opening a paper card reached its own knowledge graph. A numbered citation opened its exact bibliography record and source identifier; the source action highlighted its bibliography passage. No QA projects or edits were copied into the installed research data. Citation parsing remains heuristic and no bibliography recall/precision benchmark is claimed.

The installed service was updated successfully to schema v2. An exact comparison against the pre-update SQLite snapshot confirmed every original research record unchanged, and both PDF hashes matched. The service returned healthy with 72 indexed citations. Verification is recorded in `output/projects-citations-verification.json`.

## Zotero desktop importer — 2026-11-15

All 77 tests and the production build pass. The 21 Zotero checks use HTTP mock transport plus real PDF parsing: setup/connection errors; personal and group libraries; collection/search pagination; attachment filtering; invalid library/key rejection; exact PDF and bibliographic metadata import; project assignment; repeat-import deduplication and history; preservation of an existing scientific graph; changed-PDF separation; rejection of remote/non-PDF/missing files; attachment-parent validation; PDF/size limits; standalone PDFs; and selected item/server identity checks. The importer makes GET requests only to Zotero.

Browser checks exercised a simulated Zotero service on an isolated local test server. A paper with multiple attachments was selected, imported into a project, opened in its paper graph and displayed its Zotero link. Desktop and 390px layouts passed without horizontal overflow. Native Zotero settings could not be changed because computer-control access was unavailable. The real local API initially returned an actionable disabled-setting response. After the user enabled it directly in Zotero, live verification passed: 2 libraries and 25 collections were readable, paper search and attachment selection worked in the installed interface, and a real 13-page PDF imported into an isolated temporary workspace. Reimporting the same PDF reused its document and preserved the graph. Source-link metadata and passages were verified. The active workspace was not used for test imports.

## Scientific dependencies and claim editing — 2026-11-15

All 93 tests and the production build pass. The 16 new tests use synthetic source passages and real generated PDFs to check proof goals vs premises, theorem/lemma/proof chains, joint premises, derivation assumptions and conclusions, performed experiments vs outcomes, future proposed work, independent sentences, ambiguous/external references, source-quoted edge evidence, structure-aware bounded model inputs, draft edits without acceptance, persistence, version conflicts, acceptance after multiple edits, immutable sources, accepted relationship provenance/export and type consistency. The HTTP model test uses mock transport; no live scientific model extraction or dependency recall benchmark is claimed.

Browser QA verifies pending and reviewed claim saves without mandatory revision reasons, history/version progression, persistence after reload, reviewed experimental connections, source-highlight navigation, dependency columns and refitting when switching papers. Desktop and 390px layouts passed. QA research is isolated from active user papers. Offline extraction is conservative and incomplete; explicit relationships with matching source quotes do not prove scientific entailment or proof correctness.

Deployment verification confirmed the installed service healthy and all thirteen original tables exactly unchanged against the pre-update SQLite snapshot. All three referenced PDF hashes match. The latest user import and project membership were preserved. No model requests were made during verification. See `output/scientific-structure-verification.json`.


## CPU pipeline audit — 2026-11-15

The implementation combines structural units with exact source offsets, unique scoped references, spaCy grammar rules and document-scoped FTS5 BM25 retrieval. New tests cover cross-block proofs, previous-result references, plural/joint inputs, duplicate labels and appendix scopes, cited/external labels, comparison/negation abstention, conditional hypotheses, source gaps, equation children, circular reasoning notices, cache invalidation/rebuild/damage and canonical-data immutability during preview/search.

The independent exploratory source audit uses the existing 66-page theory PDF and eight-page Hensen fixture. PDF pages were visually checked against stored text and graph edges. The selected development set has eight expected dependencies present, five false-link cases withheld, and three documented missing named/conditional dependencies. These cases were selected after seeing initial errors; their outcomes are regression evidence, not held-out precision/recall. Whole-graph correctness, scientific validity, atomicity and experimental claim recall remain unmeasured. The experimental graph recovers the central 245-trial/result pair but omits most controls and statistical reasoning.

See `output/cpu-pipeline-audit/REPORT.md`, `final/measurements.json`, `final/manual-case-results.json` and `examples/cpu-audit-cases.json`. Reproduce with `scripts/dev/audit_cpu_pipeline.py`; source PDF hashes guard the selected-case annotations. The audit asserts unchanged canonical table digests. Existing scientific records are not automatically re-extracted.

All 118 tests, `pip check`, and the frontend type check/production build passed for the installed CPU milestone. Live verification confirms unchanged contents of all thirteen research tables and three PDF hashes. Analysis/search create only cache data; the standard installed cache path and warm reuse were verified. First installed analysis was 18.18 seconds and the cached HTTP preview was 0.088 seconds. See `output/cpu-pipeline-verification.json`; this qualifies the faster already-loaded development measurements.


## Mathematical display correction — 2026-11-15

The 118 backend checks remain passing. Nine native Node tests cover explicit math delimiters and display modes, multiline/nested environments, escaped delimiters, unclosed strings, preservation of flattened PDF text, wrapped standalone formulas, untrusted/unsupported notation, and display-equation spacing. All 32 LaTeX expressions in the three source-checked theorem transcriptions parse successfully. Tests compile the small TypeScript scanner in memory with the existing TypeScript dependency and use the installed KaTeX renderer; no new runtime dependency is needed.

Browser checks in a separate workspace with the affected 50-page PDF verify 12, 11 and 9 rendered math fragments in Theorems 1, 2 and 6 respectively, with no math errors. A saved multiline align expression keeps `[1]` inside math and exposes only the actual `[6]` citation button. Malformed notation remains readable with a failure cue, while a wrapped standalone fraction renders in the editor preview. Switching claims restores details scrollTop=0. The original PDF excerpt and enlarged dialog were inspected visually. At 390px, both the page and enlarged dialog stay within the viewport; wide math scrolls locally. No console warnings/errors were recorded. These checks validate presentation and provenance preservation, not scientific validity or automatic formula recognition.

Evidence and source-checked canonical corrections are under `output/latex-repair/`. Three pending theorem statements are corrected as explicit canonical edits with revisions; raw inputs, immutable source anchors, original statements and all scientific assessments are preserved. Other PDF-derived mathematical statements may still require transcription; the source-typography view exposes their original glyphs without guessing.


## Reusable source mathematics — 2026-11-16

135 backend tests and ten math-rendering tests pass, with frontend type checking/production build. New checks cover source version identity, presentation MathML conversion, script nonexecution, unsupported constructs, exact-zero versus thin fractions, script/root placement, matrix fences, explicit download consent, fixed-origin redirect refusal, source checksum damage, changed-PDF refusal, offline extraction without downloads, immutable evidence/assessments during pending edits, protected edited/accepted records, stale requests, durable source migration, and balanced math excerpts.

On the existing 66-page quantum-walk PDF, the exploratory audit maps 96 of 105 proposed nodes to matching versioned source units. Its 1,009 recovered math fragments parse in the installed KaTeX renderer. Three proofs are withheld (two unsupported structures and one overlong statement); six generic nodes have no safe labeled-source match. This is source/formatting coverage on one development paper, not scientific accuracy, held-out retrieval performance or proof checking.

Browser QA used a separate workspace with the real PDF and a saved official HTML fixture. It checked explicit import, source preview, bulk pending formatting, persisted source after reload, an actual repeat extraction with automatically restored math, Lemma 3.8's root/bound, full claim access from relationship previews, review pagination (40 then 80 claims), and 390px containment with zero math/console errors. The fixture served cached bytes at the download boundary; the official HTML itself was fetched separately from arXiv. Existing research is updated only through the documented pending-format transaction, with exact live diff verification recorded in `output/source-math-audit/verification.json`.

## Google Drive backups — 2026-11-16

148 backend tests and 10 frontend math tests pass; the production build passes. Thirteen backup tests cover complete database/PDF/math-source restoration, committed WAL records, edits after snapshot capture, failed-copy cleanup, corrupt or symlinked assets, unavailable/arbitrary destinations, concurrent requests, changed source imports, Drive disconnect after staging, distinct repeated backups, account discovery, unsafe ZIP paths and checksum failures. Restore refuses existing directories.

Browser QA created a full snapshot using a synthetic paper and an isolated local Drive-folder fixture, then verified persisted status after reload. The installed app was independently verified against the real library: a 12.3 MiB archive contains four papers, all thirteen tables and saved math sources; a separate restored copy matches every captured research row. All live research rows remain unchanged. Browser status selected the intended account and displayed the matching archive; no console warnings or errors were observed. The archive is verified locally; server-side upload completion is not established. Local audit artifacts are under `output/backups-audit/` and are excluded from Git.

## Shared side-panel regression — 2026-11-16

148 backend tests and 13 frontend math/geometry tests pass; the production build passes. A verified temporary clone of the five-paper library was used for all extraction and edit checks. Fresh offline extraction produced 24, 97, 35, 105 and 4 pending version-1 nodes (265 total). These counts establish successful execution on the selected corpus, not scientific accuracy or complete extraction coverage.

Browser verification reproduced Theorem 1 on page 4 of the stationary-sensing paper, including a newly extracted claim. Linked cards have one text wrapper and no width overflow; the details panel reports zero KaTeX errors. Representative nodes from all other four papers were also checked, including PDF-based fallback for unformatted mathematics, collapsed literal quotations, and separated condition labels. A synthetic long inline formula scrolls at 2,272px inside a 383px wrapper while its inspector remains 419px wide; a display matrix is also contained. Citation [1] still opens the reference viewer. At a 390px viewport, the page remains 390px wide and the 300px inspector has no horizontal overflow. These synthetic changes exist only in the QA copy.

Private artifacts and extraction/installation checks are in `output/rendering-audit/` (excluded from Git). Mathematical notation missing from the PDF text is still not inferred: original page crops provide a faithful visual alternative when supported source mathematics is unavailable.

## Editable and collapsible paper graphs — 2026-11-17

166 backend tests and 18 frontend math/geometry/presentation tests pass, as does the production build. Eighteen new backend cases cover durable card names/summaries/collapse, atomic content/presentation saves, stale bulk-operation rollback, recoverable pending/reviewed deletion and restoration, incident-link visibility, protected source records, user-authored pending links, correction evidence/history, duplicates/self-links/roles/paper scope, monotonic link versions across review, role checks on restoration, v2→v3 migration, and backup restoration of graph settings. Five presentation tests check bounded source labels/excerpts, explicit local result labels and unique proof-goal naming.

An isolated browser workspace with a synthetic paper exercised node creation/name/summary editing, individual and bulk collapse with reload persistence, pending-to-reviewed-endpoint link creation, relation/rationale and endpoint corrections, direct link selection, link deletion/restore, node deletion with incident-link hiding/restore, and drag-to-connect from a pending node. No test edited the live research library. A separate upgrade dry run copies the current library through a verified archive and asserts every original table row is unchanged, with an empty new graph table. Private evidence is under `output/graph-editing-audit/`.
