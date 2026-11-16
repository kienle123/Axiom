# Axiom — a local scientific knowledge workspace

Axiom goes beyond reference management: it breaks papers into proofs, claims, theorems, definitions and results, exposes their stated dependencies, and lets you connect papers and ideas across projects.

**Local research PDF → anchored text → candidate assertions → SQLite → interactive graph → human correction with history.**

The application works without model credentials. Offline mode proposes **source structure and explicit dependencies** using conservative heuristics. It does not perform rigorous scientific inference. An optional model adapter accepts OpenAI-compatible structured-output endpoints. All extracted knowledge is proposed for review; acceptance never automatically establishes scientific validity.

## Projects, overview maps and citations

Create a project in the sidebar, then use **Add papers** on its **Project map** or **Projects** on a library card. A paper can belong to several projects; its PDF, extraction runs and scientific graph remain shared. Imports made inside a project are added to that project automatically.

Use **Add idea** to make a research note. Drag cards to arrange them; positions persist. Drag between handles or use **Add connection** to save a labeled connection and notes. Select a card to edit it or open a linked paper's knowledge graph. Connections between paper cards and ideas are personal research organization, separate from scientific evidence relationships. Removing a paper from a project preserves its PDF, scientific records and archived map connections; adding it back restores its card.

Click a numbered marker such as **[10]**, or open **References**, to inspect parsed bibliography text and its highlighted PDF passage. DOI/arXiv links appear only when identifiers occur in the source. You may link a reference to an imported paper and open that paper's graph. The local parser currently handles numbered bibliographies; author–year citations, superscripts and damaged layouts can be missed. Missing or ambiguous references remain explicit and the original PDF is available.

## Run locally

Requires Python 3.11+ and Node 20.19+ (or Node 22.12+).

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
npm run build
cp .env.example .env
.venv/bin/python scripts/macos_service.py install --takeover-existing
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). On macOS the installer sets up a login background service and copies/verifies your research into `~/Library/Application Support/Axiom/data/`. The source workspace is retained. Runtime, private configuration and logs are also installed outside the checkout. See [persistent local installation](docs/LOCAL_SERVICE.md) for exact paths, controls, migration and recovery. Fonts, mathematical rendering and interface assets are bundled; normal offline use makes no external requests.

Import your own PDF with selectable text. PDFs are limited to 25 MB and 300 pages. To enable **Explore an example**, first download the optional [Hensen et al. (2015) arXiv v1 fixture](examples/README.md) to `examples/hensen-2015.pdf`; PDFs are not included in Git. Download it before installation to include it in your local release.

1. Import a PDF and select **Extract knowledge**.
2. Use offline suggestions or configure a model. Every run creates a new batch; exact-text duplicates are flagged, never silently merged.
3. Select a node to inspect its source, scope, and three independent assessments.
4. Choose **View in source** to inspect the actual PDF page with the source block highlighted. Click other PDF blocks to find linked assertions.
5. Use **Edit → Save changes** for pending or reviewed claims. Saving a pending claim keeps it awaiting review; acceptance is a separate action. Revision notes are optional, and every save records versioned history. Original source statements and anchors are immutable.
6. Drag between handles of two accepted nodes to create a directed typed relationship and rationale. **New assertion** adds human-authored knowledge or a hypothesis without fabricated provenance.
7. Use the review inbox for node and relationship proposals. Relationship endpoints must be accepted first.

Claim text supports inline math with `$...$` or `\(...\)` and display math with `$$...$$` or `\[...\]`. Graph cards, claim details, the review inbox and linked claims share KaTeX rendering; claim editors include a live preview. The separate LaTeX field accepts an equation body or an equation surrounded by matching delimiters. Multiline equation, align, gathered and matrix environments are supported. Invalid expressions remain readable as their original notation. Rendering does not reconstruct damaged PDF mathematics or change source statements. For source-backed claims, **Read original typesetting** shows an expandable PDF excerpt with the original glyphs. Its controls move between anchors, enlarge an excerpt or open the source page. Wide equations and excerpts scroll within their panels. A new claim selection starts at the top of the details panel.

See [LLM setup and the RAG integration design](docs/LLM_RAG.md) for the existing extraction adapter, local model configuration, and the retrieval/discussion components that still need to be implemented.

## Optional model extraction

For an installed app, edit `~/Library/Application Support/Axiom/config/.env` and run `axiomctl restart` (see the local-service guide). For a development checkout, set `.env` before starting the runner:

```dotenv
AXIOM_MODEL_BASE_URL=http://127.0.0.1:1234/v1
AXIOM_MODEL=your-structured-output-model
AXIOM_MODEL_API_KEY=
```

The example endpoint is a placeholder for your own local compatible model server. For a remote provider, use its HTTPS `/v1` base URL, model identifier, and API key. The endpoint must implement `/chat/completions` with `response_format.type=json_schema` and the supplied strict schema; compatible transport does not guarantee every server supports this feature. Providers without structured-output support fail explicitly. Remote API costs and the provider's retention policy apply.

Select **Model-assisted extraction** and explicitly consent per run. A source-ordered, structure-aware selection of up to **28,000 parsed characters** is supplied, along with passage IDs, the extraction prompt, and schema. The UI identifies partial coverage; model extraction does not yet consolidate chunks across a whole long paper. Offline analysis uses structural chunks across all stored text. Keys stay in the backend environment and are excluded from database records and graph exports. Exported run artifacts include the exact prompt version, schema version, model identifier, temperature, endpoint, supplied text blocks, raw output when available, and failures. This supports audit and replay; model determinism is not guaranteed.

The extraction provider is behind a small protocol in `backend/extraction.py`. The graph and review service do not depend on a model vendor. A live external model call has **not** been tested in this prototype; the HTTP boundary is covered with mocked compatible responses.

## Development and verification

The integration tests require the optional PDF fixture; follow [examples/README.md](examples/README.md) to download and verify it first. Development audit reports under `output/` are local artifacts and are excluded from Git.

```sh
# Terminal 1 — API
sh scripts/run-local.sh --data-dir /private/tmp/axiom-development-data --port 8002

# Terminal 2 — React development server for that isolated backend
AXIOM_DEV_API_URL=http://127.0.0.1:8002 npm run dev

# Deterministic backend integration tests and frontend type/build check
npm test
npm run build
```

The installed service can be controlled with `"$HOME/Library/Application Support/Axiom/axiomctl" status|start|stop|restart|logs`. `sh scripts/run-local.sh` is also available for manual use, but exits if the same workspace is already owned by the background service.

FastAPI's interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Both servers must remain bound to loopback. This is a single-user local application without authentication, collaboration, or Internet hosting support.

## Architecture and contracts

| Component | Responsibility |
| --- | --- |
| `backend/parsing.py` | Local text-layer parsing, source blocks and PDF coordinates |
| `backend/extraction.py` | Bounded extraction inputs, provider protocol, schema and provenance validation |
| `backend/models.py` | Typed scientific records, extraction and review contracts |
| `backend/store.py` | SQLite schema, foreign keys, transactions and revision ledger |
| `backend/main.py` | Local API, ingestion, review, graph queries and JSON export |
| `frontend/src/` | React/TypeScript workspace, React Flow graph, source viewer and human review |

- [Architecture](docs/ARCHITECTURE.md) and [evaluation](docs/EVALUATION.md).

## Export and backup

**Export graph** downloads versioned JSON containing all graph records, pending and rejected proposals, passages, extraction artifacts, and revision history. Field encodings are documented in `docs/ARCHITECTURE.md`. It includes paper text and should be treated as part of your private research corpus. It excludes PDF bytes and credentials.

For a complete local backup, stop the service and copy the entire `~/Library/Application Support/Axiom/data/` directory. Restore that directory with the app stopped. The original checkout `data/` is a retained migration snapshot, not the active workspace. There is no JSON import UI yet. JSON exports are portable and inspectable; full application restore currently uses the directory backup. Do not copy a live SQLite file without its WAL or a proper SQLite backup.

## Current limits

- Text-layer PDF parsing only. Scans need OCR elsewhere. Reading order, math glyphs and line-break hyphenation can be wrong. Raw blocks and page images remain available for inspection.
- No reliable equation LaTeX recognition, structured figure/table extraction, full section hierarchy, bibliography resolution, DOI/arXiv fetching, or supplementary-document grouping.
- Offline candidates are heuristic selections, and may be incomplete, introductory, or non-atomic. All conditions, evidence quality and validity default to unknown.
- Model output is structurally and source checked; it is **not** mathematically or physically verified. A matching quote does not establish entailment.
- No semantic cross-paper resolution, contradiction detection, graph-aware chatbot, claim split/merge workflow, or scientific benchmark corpus yet.
- Graph display starts with seven nodes and supports a focused neighborhood or up to 100 visible nodes. Node drag positions are session-local. The complete graph remains in SQLite and exports.
- Revision history is append-only through application operations, not tamper-proof against someone editing the local database.
- Database schema v2 adds projects, overview maps and reference indexes. Existing v1 databases receive an additive migration with a pre-migration SQLite snapshot. Service updates also snapshot the database and restore it if activation fails. These database snapshots exclude PDFs; scheduled full backups remain future work. Unsupported future schemas are refused.

## Zotero desktop integration

Choose **Import from Zotero** in the sidebar, or **From Zotero** in the paper library. Keep Zotero open and enable **Settings → Advanced → Allow other applications on this computer to communicate with Zotero**. This permits local applications to read the Zotero library. Axiom uses Zotero's local read API at `127.0.0.1:23119`; no Zotero password or cloud API key is required.

Browse your personal or group libraries, choose a collection, and search by title/author/year. Select papers and choose a PDF when a paper has several attachments. Choose an existing Axiom project or the general paper library, then **Import selected**. Imports copy available local PDFs, preserve Zotero bibliographic metadata, tags, collection keys and source links, and use Zotero titles/authors for new documents. Existing Axiom papers retain their titles and scientific graphs; the Zotero link is added with revision history.

An unchanged PDF reuses its existing Axiom document and can be assigned to several projects. A PDF whose bytes changed creates a separate document, preserving earlier source anchors and claims. Import results show per-paper failures, and a batch can stop after its current paper. Zotero links appear alongside a paper's References control. The JSON export includes the imported Zotero metadata inside each document's `metadata` field.

PDFs must already be downloaded or linked locally in Zotero, with the same Axiom limits of 25 MB and 300 pages. Online-only files need to be downloaded in Zotero first. This integration is a manual import: it does not automatically sync changes, import Zotero annotations/notes, modify Zotero, or use the Zotero cloud API. Changing Zotero libraries while the importer is open requires a refresh.

Implementation references: [Zotero local API](https://www.zotero.org/support/dev/web_api/v3/local_api), [read request parameters](https://www.zotero.org/support/dev/web_api/v3/basics).

## Scientific dependencies and paper structure

Under **Extract knowledge**, choose automatic structure detection, proof-based theory, derivation-based theory, experimental, or mixed. New extractions can propose theorem/lemma/proposition/corollary and proof nodes; models/assumptions/derivation steps; or performed experiments and reported experimental claims. The extraction contract is v1.2; the database remains schema v2 and existing research is preserved.

Edges record explicit direction: `theorem proved_by proof`, `proof requires lemma`, `conclusion derived_from derivation`, `derivation requires assumption`, `experimental_claim tested_by experiment`, and `experiment supports experimental_claim`. Joint premises remain linked to a common reasoning step; no single premise is asserted to imply the conclusion. Every extracted relationship includes copied source evidence. Select a connected node in **Scientific connections** to follow the chain, inspect its rationale, jump to its source passage, or review the connection after both endpoint nodes are reviewed.

The graph prioritizes scientific connections and hides paper provenance links initially; **Show source links** restores them. Dependency columns place inputs, reasoning and conclusions in context. Older sentence-only runs do not gain invented links: run a new extraction to propose structure, then review duplicates and relationships. Offline mode scans all parsed passages for explicit labels and textual cues, with a 200-node / 600-edge cap and an additional 12-sentence generic-claim limit. Model mode retains a 40-node / 100-edge limit and receives a bounded selection that prioritizes later proof/derivation sections. Neither mode checks proof correctness or guarantees complete dependency extraction.


## CPU analysis and gap inspection

Offline extraction now uses **structural chunking → scoped reference resolution → local spaCy rules**, with **SQLite FTS5/BM25** for source-context retrieval. The pinned English model is installed once with the app. Analysis runs on CPU, makes no model/API calls and never downloads a model at runtime. Missing model files fail with an actionable message.

Select a paper and open **Analysis & gaps** to inspect conditional statements, unresolved/contextual references, named results, incomplete mathematics, chunk splits, truncation and reasoning cycles. Search retrieves source chunks with buttons into the PDF. This preview writes only rebuildable cache data; use **Extract knowledge → Offline suggestions** to create a new review batch. Older graphs and edits are preserved. The preview uses automatic structure classification independently of the profile saved in an older run.

On macOS, rebuildable analysis and BM25 indexes live in `~/Library/Caches/Axiom/analysis-cache.sqlite`. PDFs, source blocks, proposals, edited/accepted knowledge, run inputs, source-unit manifests and revision history remain in `~/Library/Application Support/Axiom/data/knowledge.sqlite` and its `documents/` folder. Custom data roots use `<data-dir>/cache/`; `AXIOM_CACHE_DIR` can override the cache directory. Cache keys include source content/IDs, pipeline and chunk versions, spaCy/model versions and paper profile. Cache removal does not remove scientific records; stop Axiom before moving/removing its cache files, including any SQLite WAL/SHM companions. Old cache versions are not pruned automatically yet.

The [source audit](output/cpu-pipeline-audit/REPORT.md) records both corrected errors and known missing links. On this Mac, the 66-page theory paper took about 2.3 seconds to analyze and allocated about 2.1 MiB of cache; the eight-page experimental paper took about 1.1 seconds and 0.31 MiB. The newly installed service took 18.2 seconds for its first analysis; its subsequent cached HTTP preview took 0.088 seconds. These are individual measurements, not extraction-accuracy or performance guarantees. Named premises, implicit derivations, equations and experimental evidence chains still require substantial human review. BM25 similarity never creates a dependency.

Reproduce the read-only source/graph audit with `.venv/bin/python scripts/audit_cpu_pipeline.py --data-dir data --output /private/tmp/axiom-cpu-audit`. It writes source-containing artifacts and a separate cache, checks canonical table digests, and evaluates the selected cases only when the source PDF hash matches. Those cases were chosen during development and are not a held-out benchmark.


PDF text and LaTeX are different inputs. A PDF parser can flatten superscripts, fractions and accents, lose short formula fragments, or interleave a figure caption with a theorem. Adding math delimiters to damaged text does not restore those meanings. Corrected canonical statements can contain source-checked LaTeX while their original quotations, anchors and prior revisions remain preserved. The source-typography preview works for existing anchored claims without reparsing or rewriting their source text. The optional model and CPU extraction pipelines still require source review for mathematical fidelity.


## Reusable source mathematics

For a PDF containing a unique **versioned arXiv ID**, open **Extract knowledge → Offline suggestions** or **Analysis & gaps**, then use **Recover source mathematics → Download original math**. This explicitly requests the matching public arXiv HTML once; your PDF is not uploaded. Axiom reads its structured statements and presentation MathML, converts supported notation into KaTeX-compatible math, and saves a snapshot under `<data-dir>/math-sources/<document-id>/`. A matching numbered statement or proof goal and source-language overlap are required. Ambiguous matches, unsupported structures and overly long statements remain unchanged.

After import, **new offline extractions automatically reuse the saved notation without a download**. You can preview and format existing untouched pending claims; saving keeps them pending and creates revision history. Accepted claims, prior edits, original quotations, anchors, assessments and scientific relationships are preserved. This replaces the earlier paper-specific manual transcription approach for supported source-backed papers. A PDF alone still does not supply recoverable LaTeX for every expression; missing/unversioned arXiv sources and unsupported math require source review or another recovery method.

Source snapshots are durable evidence, separate from the disposable analysis cache. Full data-directory backups and workspace migration retain them; JSON exports omit the snapshot files and include a notice. The original PDF and **Read original typesetting** remain available. Source HTML can also contain conversion mistakes, so syntax success and source matching do not establish mathematical correctness.

The quantum-walk test recovers notation in 96 of 105 proposed nodes, containing 1,009 math fragments that parse in KaTeX. Six nodes have no safe labeled-source match, two proofs contain unsupported structures, and one proof exceeds the statement limit. See [source-math verification and limitations](output/source-math-audit/REPORT.md). Review cards and relationship previews use formula-safe excerpts; the review inbox loads forty claims and forty connections initially, with separate controls to show more. Open a claim for its complete statement and equations.
