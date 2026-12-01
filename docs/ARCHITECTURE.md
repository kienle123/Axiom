# Architecture and initial scientific contracts

Status: implemented vertical slice, database schema v3; extraction contract v1.2. These definitions are a reviewable starting proposal. They should be evaluated with physicists before semantic entity resolution or automated scientific judgments are introduced.

## Component boundaries

The browser talks only to the loopback FastAPI service. The API owns transactions and local files. Parsing produces immutable text blocks with location anchors. Model extraction receives a bounded structure-aware selection of these blocks; the offline heuristic scans all parsed blocks; model output cannot write the database directly. Validation checks schema, candidate references, and copied source passages. Successful batches enter proposal storage. Explicit review creates accepted graph records. A portable JSON export contains every stored layer.

The installed macOS application runs as a per-user LaunchAgent from a versioned runtime under Application Support. Persistent research and configuration live outside the checkout, with private logs under Library/Logs. `backend/run.py` owns the workspace lock, environment loading and rotating log setup; `backend/workspace/migration.py` verifies and publishes a copied SQLite/PDF workspace; `scripts/macos/service.py` manages installation and service lifecycle. See `LOCAL_SERVICE.md` for the operational contract and retained-original rollback behavior.

SQLite is adequate for the current one-user, one-paper flow, typed edge queries, and small neighborhood traversal. No specialized graph database, vector service, orchestration framework, remote file store, or distributed worker is needed. Foreign keys and transaction-scoped writes protect graph integrity. Version numbers prevent one review or edit from silently overwriting a newer one.

## Library decisions

| Decision | Rationale and reconsideration point |
| --- | --- |
| FastAPI + Pydantic | Explicit validated extraction/review contracts and inspectable local API. |
| SQLite + Python sqlite3 | A portable local database with atomic review/revision transactions. Additive v1/v2→v3 migration with a SQLite backup; PostgreSQL only when concurrency requires it. |
| PyMuPDF text blocks | Direct page text, bounding boxes, PDF bytes and rendered page images make provenance auditable. This is a baseline text parser, not reliable scientific document reconstruction. PyMuPDF licensing must be reviewed before distributing the app under an incompatible license. |
| Docling deferred | Its richer document model, layout, OCR, table and formula capabilities merit evaluation against an annotated physics corpus. A production integration would implement the same anchored-block boundary. No comparative benchmark has been run, so no accuracy superiority is claimed. |
| React Flow | Interactive editable cards, selection, pan/zoom, handles, and small focused neighborhoods fit the first workflow. Cytoscape.js offers graph exploration and graph-analysis capabilities to reconsider when large graphs dominate. No scale benchmark has been run. |
| KaTeX | Render explicit math delimiters in canonical claim text and optional standalone LaTeX with trust disabled. Editors have live previews; malformed expressions retain their raw notation. Source quotations are never rewritten. Rendering success never verifies mathematical correctness. |
| Compatible HTTP provider | Keeps scientific data independent of a vendor SDK. Additional native-provider transports can implement the protocol. No provider-specific persistence. |

Primary references consulted: [FastAPI uploads](https://fastapi.tiangolo.com/tutorial/request-files/), [PyMuPDF text blocks](https://pymupdf.readthedocs.io/en/latest/textpage.html), [Docling](https://docling-project.github.io/docling/), [React Flow custom nodes](https://reactflow.dev/examples/nodes/custom-node), [Cytoscape.js](https://js.cytoscape.org/).

## Ontology

Node types: concept, claim, assumption, mathematical_relation, method, model, evidence, source, theorem, lemma, proposition, corollary, proof, experiment and experimental_claim. Two explicit structural extensions accommodate the brief: derivation for simultaneous premises and hypothesis for proposals that are not established knowledge. Human-authored hypotheses have unknown validity by default. Extractors are forbidden from creating source nodes or assigning assessments; ingestion creates structural sources.

Concepts are vocabulary/entities, not truth-valued assertions. A mathematical relation can be its own node for provenance and reuse; `latex` is also an optional structured field on any knowledge record. Conditions, parameters, units, uncertainties, and assumptions remain separate fields. The prototype does not parse units, resolve notation, verify equations, or establish scientific entailment.

Interpretation is separately typed as author_assertion, observation, human_interpretation, hypothesis, or unknown. Review status and scientific assessments are orthogonal. A hypothesis node does not become a verified result through acceptance. Reviewers can explicitly update any of the three assessment dimensions, with an auditable revision reason; no model assigns them.

### Directed relationship meanings

Every statement below describes **source → target**. Types are enumerated and endpoint existence is enforced; schema validation cannot establish scientific correctness. `reported_in` requires a source target, and `uses_method` / `measured_by` require a method target at acceptance/creation.

| Relationship | Meaning |
| --- | --- |
| requires | The source depends on the target condition, assumption, or co-premise. It does not mean the target alone implies the source. |
| derived_from | The source is claimed to follow from the target result or derivation, with its recorded premises. This is a claimed derivational dependency, not an automatically checked entailment. |
| supports | The source provides defeasible evidence or reasoning in favor of the target. It is not logical implication. |
| contradicts | The source is claimed incompatible with the target under explicitly reconciled definitions and regimes. Review of those regimes is required. |
| generalizes | The source has wider scope and includes the target as a special case. |
| specializes | The source is a restricted case of the target. |
| approximates | The source is an approximation to the target under recorded conditions. |
| equivalent_to | The source and target are claimed equivalent under stated definitions and assumptions. Conceptually symmetric; stored with one explicit direction, no inverse is automatically inserted. |
| investigates | The source study/model/method examines the target scientific entity or proposition. |
| uses_method | The source uses the target method. |
| measured_by | The source quantity or observation is measured using the target method. |
| proved_by | Mathematical claim → its proof record. Proof validity is not established by this edge. |
| tested_by | Experimental claim → the performed experiment that tests it. |
| reported_in | The source record is anchored to the target source document. This records provenance, never scientific support. |

No relationship represents semantic similarity or generic confidence. Contradiction/equivalence are reviewable scientific assertions, not consequences of numerical differences or lexical similarity.

For a conclusion requiring **A and B simultaneously**, create a derivation D, `D requires A`, `D requires B`, and `conclusion derived_from D`. `requires` edges from D denote its joint premise set. Do not create separate pairwise implications from A and B to the conclusion. The prototype can store this representation; it has no inference engine or completeness proof for premise sets.

## Storage schema

| Table | Important fields / invariants |
| --- | --- |
| documents | UUID, unique content SHA-256, original filename, inferred/PDF title and authors, page count, parser metadata and warnings, timestamp. PDF stored using UUID, independent of user filenames. |
| passages | UUID, document FK, one-based page, bounding box, normalized text. Original raw text and raw rectangles remain in document parsing metadata. |
| runs | Document FK, offline/model mode, running/complete/failed status, configuration, exact supplied inputs, raw output when available, error and timestamp. No credentials. |
| proposals | UUID, document/run FKs, node/edge kind, current canonical payload with immutable source fields and original proposal revision, pending/accepted/rejected state, optimistic version and timestamp. |
| nodes | UUID, optional document/proposal FKs, current normalized scientific payload, version, creation time. Structural source nodes exist independently of extraction. |
| edges | UUID, accepted-node endpoint FKs, enum supplied through API, rationale, optional originating proposal, timestamp, unique `(source,target,type)`. No self links. |
| revisions | Entity UUID, operation, version, before and after snapshots, human note, UTC timestamp. Written in the same transaction as the operation. |

Schema v2 also includes `projects` and `project_documents` (many-to-many membership without copied PDFs); `overview_nodes` and `overview_edges` (versioned personal cards/connections, archived connections and independently saved positions); and `citations` and `citation_indexes` (source-backed bibliography fragments, anchors, source identifiers and optional user-selected local paper links). These six tables are separate from accepted scientific nodes/edges. Schema v3 adds `graph_customizations` for names, summaries, collapse state and recoverable deletion; the export includes all fourteen tables. Citation `anchors` is JSON encoded.

Existing v1/v2 databases are snapshotted using SQLite's backup API before a transactional additive migration. Unsupported future versions are refused. Service activation has a separate pre-update snapshot and restores the old database and service files after activation failure. Snapshots do not include PDFs and are not a scheduled full-backup system.

Scientific data contracts are in `backend/core/models.py`; `Extraction.model_json_schema()` produces the extraction schema. The provider uses an equivalent strict variant where all object properties are required and extras are forbidden. Python validation is repeated after generation. The schema includes source anchors, exact original statement, canonical statement, interpretation, assumptions, conditions, parameters, units, uncertainty, optional LaTeX, concepts, notes and the three independent assessments.

Review acceptance creates a new node and a `reported_in` edge atomically. The proposal's original extraction payload remains intact; corrected canonical content enters the node and revision ledger. Rejection only changes proposal status and adds a revision. Editing accepted knowledge checks its version and records before/after snapshots. Neither review nor editing can change original source statements or anchors. Future parser corrections require a new versioned parsing/provenance workflow, not in-place overwrite.

### Provenance precision

PDF anchors use one-based pages and `[x0,y0,x1,y1]` in **displayed-page top-left PDF points**. Original PyMuPDF rectangles use unrotated coordinates; rotation is applied for display and raw rectangles are retained. The page viewer scales these rectangles against the displayed page dimensions. Anchors are block-level, not exact glyph-level: the quote can occupy a subset of the highlighted block.

Quotes must be contiguous matches after whitespace normalization in an actually supplied block. Original extracted statements must be contained in an anchored quote. These checks prove only a text match, not that the source entails the normalized claim. Model-provided LaTeX is unverified. No parser confidence score is fabricated.

### Export format v3

`GET /api/export` returns `format=axiom-knowledge-graph`, `schema_version=3.0`, an export timestamp, and `tables` arrays. Tables contain the exact SQLite records listed above. Fields named `payload`, `metadata`, `warnings`, `bbox`, `config`, `input`, `output`, `before`, and `after` contain JSON-encoded strings when the underlying field is JSON; output may be invalid raw model text or null on a failed request. Decode according to the table contract. Plain fields such as passage text and rationale remain strings.

PDF bytes are deliberately external to this JSON; document IDs and hashes identify files under `documents/<id>.pdf` in the data directory. A complete backup includes the whole stopped data directory. JSON reimport, JSON-LD and remote sync are future work. No graph state relies on conversation memory.

## Scientific and engineering risks

1. **Source match is weaker than scientific support.** Copied text can be inaccurately normalized, underqualified, or contradicted elsewhere. Human review and separate validity assessments are necessary.
2. **PDF text corruption.** Multi-column order, symbols and line-break hyphens can corrupt propositions. Raw blocks, warning labels and original page images provide inspection; no automatic equation claims are made.
3. **Missing conditions and conjunctions.** Unknown fields must stay explicit. A derivation node permits joint premises but the prototype cannot prove that the set is complete.
4. **Entity resolution and contradictions.** Exact-text duplicates are flagged; nothing is merged. Cross-paper reasoning is deferred until definitions, uncertainties and regimes can be reconciled.
5. **Provider compatibility and failures.** A schema-capable endpoint is required. Timeouts and invalid results leave failed audit records; no partial candidate batches are committed. Live provider behavior needs testing with a chosen model.
6. **Local operational scope.** Bind to loopback. Host/origin checks prevent unrelated origins from using the API, but there is no authentication or multi-user isolation. Database files remain editable by their owner. This is not production hosting software.
7. **Incomplete extraction coverage.** The 28,000-character budget is explicit. The example includes supplementary-looking later content, but only the supplied subset is analyzed; no full-document recall claim is justified.

Researcher checkpoints before the next scientific milestone: confirm node/edge semantics; select annotated claim boundaries; define assessment rubrics; specify how derivations, uncertainty, notation scopes and evidence are reconciled across papers. Those decisions should precede automated inference or claims of scientific reliability.

## Zotero desktop boundary

`backend/sources/zotero.py` issues read-only requests to the fixed loopback Zotero API. Library IDs and object keys are validated; redirects are not followed over HTTP. A selected attachment must belong to the selected item and be a PDF. Only Zotero-provided local file URLs are read, with regular-file, file-size and normal PDF parser checks. No arbitrary file path or remote URL is accepted from the browser. Import requests pin Zotero's server ID when available and verify the selected title before reading the attachment.

PDF import uses the existing content-hash deduplication path. Zotero titles/authors seed new documents; matching existing documents retain their graph and title. `documents.metadata.zotero_sources` preserves item/attachment identifiers, versions, bibliographic metadata, tags, collection keys and Zotero links, with changes recorded in the revision ledger. No Zotero tables, credentials, schema migration, or automatic sync job are introduced. Collections filter the source library; users choose an existing Axiom project for import.

## Editable proposals and extraction v1.2

`PATCH /api/nodes/{id}` accepts pending node proposals and accepted nodes, with optimistic versions and immutable source statements/anchors. A pending edit updates its current canonical payload and writes `edit_proposal` history without accepting it. The original extraction remains in the first proposal revision and the immutable run output. Acceptance uses the current version and canonical payload. Optional revision notes default to an explicit save note. Type changes cannot violate existing reviewed relationship roles.

Extracted edges require source anchors validated against supplied passages. Pending edge payloads retain them; reviewed graph edges retrieve the anchors from their originating proposal, so the existing SQL edge table remains compatible; export v3 also includes graph customizations. Legacy proposals without relationship anchors remain readable. All generated assessments remain unknown.

Offline source-structure heuristics recognize explicitly labeled local results, uniquely resolvable references, explicit derivation inputs and performed-procedure/result pairs. External or ambiguous result labels are not resolved as local premises; proof goal labels are excluded from the proof's inputs. Joint inputs use common proof/derivation nodes. Future proposed experiments are not represented as performed work. Offline analysis permits 200 nodes/600 edges, with a separate 12-sentence generic-claim selection limit. Model output remains capped at 40 nodes/100 edges. Selection and truncation diagnostics remain explicit. The configured model receives the paper profile, expanded role definitions and edge-evidence requirements. Its input remains bounded to 28,000 characters, prioritizing source headings and later reasoning passages. No unrestricted inference engine or proof checker is introduced.


## Versioned CPU analysis cache

`extraction/chunking.py` groups immutable source blocks into labeled results, proofs, sections and prose. Every unit records exact source offsets; bounded retrieval children retain their structural parent. Equations can be indexed as children without breaking a proof. This remains a text-based finite-state parser; it does not recover typography, formulas or a complete document hierarchy.

`extraction/pipeline.py` resolves numbered references with local/appendix scopes and unique-target checks, excludes proof goals from premises, and requires sentence-local use cues. `extraction/local_nlp.py` supplies CPU-only spaCy sentence/grammar parsing and Matcher/DependencyMatcher rules. Negation, future language and comparisons can cause conservative abstention. Their scope is not semantically validated. Directed reasoning-cycle detection emits a notice, rather than deleting a possible joint/circular proof automatically. Experimental `supports`/`tested_by` pairs are excluded from that cycle test.

`retrieval/cache.py` owns an independent SQLite cache containing version-keyed analysis JSON, chunk records and an FTS5 BM25 index. Retrieval is scoped to the selected document/source version and never writes scientific edges. Cache entries are immutable; source/profile/model/pipeline changes invalidate them. Broken JSON entries rebuild; a damaged SQLite file produces recovery guidance without deleting it. Old versions accumulate until the disposable cache is cleared with the app stopped. No embedding vectors are stored.

`retrieval/service.py` exposes read-only scientific previews at `GET /api/documents/{id}/analysis` and `/analysis/search?q=...`. They may populate the cache, but do not add extraction runs, proposals or accepted research. Durable offline runs preserve all supplied source passages, model/rule identity, diagnostics and offset manifests; cache loss cannot erase the evidence behind existing proposals or edits. An app reinstall validates the installed spaCy model before interrupting the running service.


## Mathematical display and PDF typography

`mathSegments.ts` supplies one explicit-math boundary scanner to both the KaTeX renderer and citation recognizer. It handles escaped delimiters, matching inline/display delimiters, nested supported environments, and unclosed source strings. A citation-shaped bracket inside an equation or matrix is retained inside that math segment. Invalid LaTeX stays verbatim with a visible failure cue. Display-equation spacing consumes redundant adjacent source newlines at render time; stored text is unchanged. Standalone formula fields accept bodies and matching outer delimiters, with a live preview.

`SourceTypesetting.tsx` displays the existing PDF page image through a bounded SVG viewBox around a source anchor, including padding for scripts. It uses stored displayed-page coordinates and page dimensions, provides anchor navigation and enlargement, and opens the original Source reader. This is a PDF excerpt, not a LaTeX reconstruction or a replacement for canonical user edits. The enlargement dialog is portaled above the workspace stacking contexts. Source images and copied quotes remain distinct evidence views.

The details pane resets its scroll position when switching claims or tabs. It uses readable body-sized claim text and a wider desktop panel; long display equations and PDF excerpts scroll locally without widening the page.


## Source-math enrichment

`sources/math_parser.py` parses version-declared arXiv LaTeXML HTML as inert data. Script/style content is ignored. Supported presentation MathML is normalized into KaTeX-compatible notation for fractions, roots, scripts, accents, matrices and operators. Author-defined TeX is retained in the evidence index but never executed. Unsupported elements cause abstention for the whole statement/proof. Numbered environments and proof goals index source units; duplicate labels, insufficient source-language overlap and overlong statements prevent a match.

`sources/math_html.py` detects the versioned ID from the first two PDF pages and verifies stored PDF bytes against the import checksum. Source download is an explicit request to the fixed official arXiv HTML origin, without redirects, PDF upload or model calls. Importing the snapshot changes no scientific database records. HTML and index checksums, source version and PDF checksum bind the durable files in `data/math-sources/`. Saved source evidence is reusable offline and preserved during full workspace migration. It is separate from the disposable NLP/BM25 cache.

OfflineProvider first runs/reuses the PDF analysis, then enriches canonical proposal text from the saved source. Source input quotes/anchors and all assessments remain unchanged. Run configuration records the enrichment version, source URL/hash, PDF hash, matched unit IDs and skipped nodes; output records the resulting math. Original PDF-based analysis/cache manifests remain distinct from this additional source layer. Graph dependency extraction still uses the existing source-evidence rules; typesetting recovery does not validate or silently rewrite relationships.

The source-math API exposes local status and a concrete formatting plan. Existing-claim application is an atomic transaction limited to selected untouched pending proposals and the requested snapshot hash, with optimistic checks and revision records. Accepted records and edited/explicit-math proposals are protected. The frontend previews examples before bulk formatting and displays exclusions. Formula-safe preview truncation never changes saved statements or splits an explicit equation; full details remain accessible. The review inbox paginates claims and connections separately to bound eager math rendering.

## Google Drive desktop backups

`backend/workspace/backups.py` exposes account discovery/status at `GET /api/backups` and full-snapshot creation at `POST /api/backups`. The destination must be an available discovered Google Drive for desktop account, separate from the working data root. A per-process lock prevents overlapping operations. No database schema or model configuration changes are introduced.

SQLite online backup captures a consistent database. Only its referenced immutable PDFs and corresponding durable math sources are staged; source hashes and pointers are checked, SQLite integrity/FKs and PDF hashes are verified, and every ZIP entry has a manifest checksum. A verified local archive is copied to a unique partial file, checked and renamed in My Drive/Axiom Backups. Existing backups are never overwritten or pruned. Last-success metadata is stored separately in `data/backup-status.json`; research tables are unchanged. Upload status belongs to Drive, not the API.

`scripts/ops/backup_workspace.py` verifies a ZIP and optionally publishes a checked restored copy into a new directory. It validates archive paths and refuses to overwrite existing folders. Restoring the installed library is a separate stopped-service operation. See [backup operation and recovery](BACKUPS.md).

## Shared side-panel rendering

`CitedText` owns one text-flow wrapper around prose, citation controls and math fragments. Flex-based linked-claim cards therefore have two children (icon and text), rather than one flex item per fragment. Explicit inline and display formulas have bounded, independently scrollable wrappers; prose wraps normally and conditions/assumptions use separate label/value rows. Source-reader layout responds to its available container width, including the space left by an open inspector. Desktop detail panels retain a readable minimum width, and the whole workspace stacks its panels when their container becomes too narrow.

`PdfExcerpt.tsx` uses checked displayed-page crop geometry from `sourceGeometry.ts` to render the original local PDF notation. Source evidence boxes display that crop by default, with unmodified extracted quotations in a disclosure. `SourceTypesetting` automatically expands when a statement contains mathematical symbols outside explicit math delimiters; this is a display hint, not mathematical reconstruction. The same components serve existing records and future offline/model proposals. No extraction, source quotation, assessment, relationship or revision is rewritten by this presentation change.

## Paper graph editing and presentation

`workspace/graph_editing.py` handles active/deleted visibility, optimistic presentation versions, user-authored pending links, link corrections and restoration. `graph_customizations` has one optional row per node/link, with a JSON payload, deletion flag, version and paper FK. The union of accepted nodes and pending proposals remains the scientific source of truth; presentation does not modify Knowledge or the extraction contract v1.2. Schema-v1/v2 upgrades create a pre-migration SQLite backup and retain every previous row.

`PATCH /graph/nodes/{id}/presentation` and atomic batch `PATCH /graph/presentation` store card state. `PATCH /nodes/{id}` can atomically save scientific content plus presentation, checking both versions. `POST /edges` creates a human-authored pending edge when either endpoint is pending (associated with that endpoint's original run, explicitly marked as human-created); otherwise it creates a reviewed user edge. This never accepts the endpoints or rewrites run outputs. Scientific links are scoped to one paper.

`PATCH /edges/{id}` corrects source, target, type and rationale with semantic and graph-version guards. Changes of direction/endpoints/type clear current anchors; the original edge/evidence remains in revisions and raw extraction output. Existing reviewed links cannot be retargeted to pending endpoints. Duplicate, self and role-invalid links are rejected.

`DELETE /graph/nodes/{id}` and `/graph/edges/{id}` set recoverable deletion state. Graph queries and paper counts omit deleted nodes and links hidden by endpoints. `GET /graph/deleted` exposes explicit deletions; `POST /graph/deleted/{kind}/{id}/restore` revalidates roles and visibility. Explicitly deleted links stay deleted when a node is restored. Source objects/provenance are protected. Source-math formatting skips deleted proposals and rechecks deletion within its write transaction. History records semantic and graph-view versions separately and is read chronologically. No cascade destroys scientific rows.

Frontend cards use a user name or source-based default, plus an editable/ bounded source summary when expanded. Proof labels can use a unique `proved_by` goal. React Flow changes keep current session drag positions through edits/collapse, while durable collapse state is read from SQLite. Link editing, deleted-item restoration, and global collapse controls are available from each paper graph.
