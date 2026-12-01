# Using Axiom

For installation, see [the README](../README.md) and [the macOS service guide](LOCAL_SERVICE.md).

## Projects, overview maps and citations

Create a project in the sidebar, then use **Add papers** on its **Project map** or **Projects** on a library card. A paper can belong to several projects; its PDF, extraction runs and scientific graph remain shared. Imports made inside a project are added to that project automatically.

Use **Add idea** to make a research note. Drag cards to arrange them; positions persist. Drag between handles or use **Add connection** to save a labeled connection and notes. Select a card to edit it or open a linked paper's knowledge graph. Connections between paper cards and ideas are personal research organization, separate from scientific evidence relationships. Removing a paper from a project preserves its PDF, scientific records and archived map connections; adding it back restores its card.

Click a numbered marker such as **[10]**, or open **References**, to inspect parsed bibliography text and its highlighted PDF passage. DOI/arXiv links appear only when identifiers occur in the source. You may link a reference to an imported paper and open that paper's graph. The local parser currently handles numbered bibliographies; author–year citations, superscripts and damaged layouts can be missed. Missing or ambiguous references remain explicit and the original PDF is available.

## Extract and review knowledge

1. Import a PDF and select **Extract knowledge**.
2. Use offline suggestions or configure a model. Every run creates a new batch; exact-text duplicates are flagged, never silently merged.
3. Select a node to inspect its source, scope, and three independent assessments.
4. Choose **View in source** to inspect the actual PDF page with the source block highlighted. Click other PDF blocks to find linked assertions.
5. Use **Edit → Save changes** for pending or reviewed claims. Saving a pending claim keeps it awaiting review; acceptance is a separate action. Revision notes are optional, and every save records versioned history. Original source statements and anchors are immutable.
6. Drag between node handles or use **Add link** to create a directed relationship and rationale. Links involving pending nodes remain pending until both endpoints and the link are reviewed. **New assertion** adds human-authored knowledge or a hypothesis without fabricated provenance.
7. Use the review inbox for node and relationship proposals. Relationship endpoints must be accepted first.

Claim text supports inline math with `$...$` or `\(...\)` and display math with `$$...$$` or `\[...\]`. Graph cards, claim details, the review inbox and linked claims share KaTeX rendering; claim editors include a live preview. The separate LaTeX field accepts an equation body or an equation surrounded by matching delimiters. Multiline equation, align, gathered and matrix environments are supported. Invalid expressions remain readable as their original notation. Rendering does not reconstruct damaged PDF mathematics or change source statements. Inside **Full statement**, **Read original typesetting** shows an expandable PDF excerpt with the original glyphs and opens within that section when the statement has unformatted mathematical symbols. Expand **Source provenance** for original PDF blocks and **Extracted quotation** for preserved text. Its controls move between anchors, enlarge an excerpt or open the source page. Wide equations and excerpts scroll within their panels. A new claim selection starts at the top of the details panel.

## Navigate a paper

The **Paper outline** groups results, intermediate results, foundations, arguments and experiments. Select an entry to open its connected neighborhood. **Overview** shows a bounded selection of results and direct arguments. **All nodes** opens the full current view, with a show-all control for papers over 100 nodes. Search includes custom names and summaries.

Each paper shows the newest successful extraction alongside reviewed nodes and saved edits. A successful replacement discards untouched earlier proposals and their raw extraction snapshots. A failed extraction leaves the current graph available. Review history and the source passages used by saved records stay with those records.

New extractions reuse a reviewed node or saved draft when its original proposal and source evidence match. Wording and typesetting corrections carry forward, and newly proposed links use the saved node. Changes to assumptions, conditions or other scientific fields retain the distinct versions. Results that share a number can still refer to different statements in different parts of a paper.

**Knowledge details** leads with a name, a summary or labeled source excerpt, and clickable connections. **Prerequisites** and **Consequences** trace recorded dependencies across multiple steps, including unreviewed links; unrelated and contradictory statements are listed separately. Dependency arrows run from inputs to results, while stored relations such as `theorem proved_by proof` retain their original meaning. Dashed links remain unreviewed, not verified evidence. Traces are not restricted by the overview limit.

**View in source** highlights and scrolls to the PDF passage. Clicking a passage opens its knowledge directly in the inspector; a selector handles multiple linked nodes, and unlinked passages are identified explicitly. **Back** restores the previous selection, graph view and camera, filters or PDF page within the current session. Full statements, original typesetting, conditions, assessments, provenance and history are expandable. Node/link editing and review controls remain available.

Select a claim, theorem, or equation and click **Visualize**. Axiom can plot scalar equations and bounds from the full statement or a directly linked equation. When multiple expressions are available, choose one in the plot window. Shading marks the region that satisfies an inequality. Move the parameter and range sliders to explore the curve. **Close** returns to the graph. Reopening starts with fresh slider defaults.

## Edit and collapse a paper graph

Use **Add node** to create a statement in the open paper. Select a node and choose **Edit** to change its canonical statement, type, name or card summary. Source quotations and anchors stay immutable. Editing a pending candidate keeps it pending.

Expanded cards show the node name and a short summary. **Collapse all** changes the cards to compact circles with short names below them and gives the connections their own space between rows and columns. Select a circle or its label to see the full name and details. Hover over a link or focus it with the keyboard to see the relationship label. **Expand all** returns to cards, and each node also has its own chevron. Names, summaries and collapse state survive reload and travel with full backups and JSON exports. Default names use the paper’s headings, short source phrases or linked results where available. Axiom uses a source excerpt when it cannot identify a short phrase. Graph drag positions remain session-local.

Click a link on the graph, or **Link details → Edit link** under its connections, to change its endpoints, type or rationale. Endpoints must belong to the same paper; use project maps for cross-paper connections. A reviewed link requires reviewed endpoints. Correcting a link's endpoints/direction/type preserves the original evidence in history and clears it from the corrected link rather than presenting that evidence as support for your change.

Use the node's trash control or the link editor's **Delete** action to remove it from the active graph. **Deleted items → Restore** brings it back. Deleting a node hides its incident links; restoring it reveals those links except ones you deleted separately. Restore connected nodes before restoring a separately deleted link. Node/link types are rechecked at restoration, so conflicting edits to another node can require correction first. Original PDFs, extraction outputs, review states and prior history remain stored. Imported source records and automatic provenance links are protected.

Deletion applies to that stored item. A later extraction is a separate review batch and can propose the same content again; nothing is silently merged or permanently purged.

## Zotero desktop integration

Choose **Import from Zotero** in the sidebar, or **From Zotero** in the paper library. Keep Zotero open and enable **Settings → Advanced → Allow other applications on this computer to communicate with Zotero**. This permits local applications to read the Zotero library. Axiom uses Zotero's local read API at `127.0.0.1:23119`; no Zotero password or cloud API key is required.

Browse your personal or group libraries, choose a collection, and search by title/author/year. Select papers and choose a PDF when a paper has several attachments. Choose an existing Axiom project or the general paper library, then **Import selected**. Imports copy available local PDFs, preserve Zotero bibliographic metadata, tags, collection keys and source links, and use Zotero titles/authors for new documents. Existing Axiom papers retain their titles and scientific graphs; the Zotero link is added with revision history.

An unchanged PDF reuses its existing Axiom document and can be assigned to several projects. A PDF whose bytes changed creates a separate document, preserving earlier source anchors and claims. Import results show per-paper failures, and a batch can stop after its current paper. Zotero links appear alongside a paper's References control. The JSON export includes the imported Zotero metadata inside each document's `metadata` field.

PDFs must already be downloaded or linked locally in Zotero, with the same Axiom limits of 25 MB and 300 pages. Online-only files need to be downloaded in Zotero first. This integration is a manual import: it does not automatically sync changes, import Zotero annotations/notes, modify Zotero, or use the Zotero cloud API. Changing Zotero libraries while the importer is open requires a refresh.

Implementation references: [Zotero local API](https://www.zotero.org/support/dev/web_api/v3/local_api), [read request parameters](https://www.zotero.org/support/dev/web_api/v3/basics).

## Scientific dependencies and paper structure

Under **Extract knowledge**, choose automatic structure detection, proof-based theory, derivation-based theory, experimental, or mixed. New extractions can propose theorem/lemma/proposition/corollary and proof nodes; models/assumptions/derivation steps; or performed experiments and reported experimental claims. The extraction contract is v1.2; the database uses schema v3 and existing research is preserved.

Edges record explicit direction: `theorem proved_by proof`, `proof requires lemma`, `conclusion derived_from derivation`, `derivation requires assumption`, `experimental_claim tested_by experiment`, and `experiment supports experimental_claim`. Joint premises remain linked to a common reasoning step; no single premise is asserted to imply the conclusion. Every extracted relationship includes copied source evidence. Select a connected node in **Scientific connections** to follow the chain, inspect its rationale, jump to its source passage, or review the connection after both endpoint nodes are reviewed.

The graph prioritizes scientific connections and hides paper provenance links initially; **Show source links** restores them. Dependency columns place inputs, reasoning and conclusions in context. Older sentence-only runs do not gain invented links: run a new extraction to propose structure, then review duplicates and relationships. Offline mode scans all parsed passages for explicit labels and textual cues, with a 200-node / 600-edge cap and an additional 12-sentence generic-claim limit. Model mode retains a 40-node / 100-edge limit and receives a bounded selection that prioritizes later proof/derivation sections. Neither mode checks proof correctness or guarantees complete dependency extraction.

Offline extraction links matching theorem restatements to their proof, even when the proof is elsewhere in the paper. When the authors give a proof location and restate the same result there, Axiom can link to the opening argument in that section. It also links explicitly named results to a joint derivation when the authors say which inputs they combine. Inspect the edge's source passages to check each match.

When an author points to a calculations section without listing the complete chain, Axiom can propose links from there using matching named topics, an unambiguous match between numbered results, and proof inputs found in separate passages. These links are marked as inferred in their rationale and cite the passages used. Check the parameter choices and assumptions when reviewing them.

## Reusable source mathematics

For a PDF containing a unique **versioned arXiv ID**, open **Extract knowledge → Offline suggestions** or **Analysis & gaps**, then use **Recover source mathematics → Download original math**. This explicitly requests the matching public arXiv HTML once; your PDF is not uploaded. Axiom reads its structured statements and presentation MathML, converts supported notation into KaTeX-compatible math, and saves a snapshot under `<data-dir>/math-sources/<document-id>/`. A matching numbered statement or proof goal and source-language overlap are required. Ambiguous matches, unsupported structures and overly long statements remain unchanged.

After import, **new offline extractions automatically reuse the saved notation without a download**. You can preview and format existing untouched pending claims; saving keeps them pending and creates revision history. Accepted claims, prior edits, original quotations, anchors, assessments and scientific relationships are preserved. This replaces the earlier paper-specific manual transcription approach for supported source-backed papers. A PDF alone still does not supply recoverable LaTeX for every expression; missing/unversioned arXiv sources and unsupported math require source review or another recovery method.

Source snapshots are durable evidence, separate from the disposable analysis cache. Full data-directory backups and workspace migration retain them; JSON exports omit the snapshot files and include a notice. The original PDF and **Read original typesetting** remain available. Source HTML can also contain conversion mistakes, so syntax success and source matching do not establish mathematical correctness.

### Use TeX references in offline extraction

For a paper with a unique versioned arXiv ID, choose **Extract knowledge → Offline suggestions → Download TeX references**. Axiom downloads the public source once, binds it to that PDF, and saves it alongside any HTML snapshot. It reads supported TeX environments, labels, and simple reference commands as text. Raw TeX is never compiled.

Run **Propose knowledge** with **Use saved TeX references for this extraction** checked. Axiom adds pending dependency links when it can uniquely match the referenced result and explicit use to the PDF. It reports the number added and records the reasons for withheld links in the current run export. Equation-only labels, implicit dependencies, and complex macros are outside this pass. Uncheck the option for a PDF-only dependency run with the same paper settings.

### Find related passages offline

Choose **Extract knowledge → Offline suggestions → Download MiniLM** to save the CPU model and its tokenizer once. Select **Use local MiniLM for this extraction** to search the same paper for source passages related to isolated nodes and unresolved references. Subsequent runs can work offline and reuse unchanged chunk embeddings. Axiom continues with its standard offline rules if the local model is unavailable.

Open **Semantic source candidates** in the **Review inbox** or **Analysis & gaps** to compare the query and matching PDF passages. Similarity ranks passages for review. Scientific links still need supporting source evidence.

Model files live under `<data-dir>/models/all-MiniLM-L6-v2/`. The disposable `semantic-embeddings.sqlite` cache lives beside the offline analysis cache. On a standard macOS install this is `~/Library/Caches/Axiom/`.

## Export and backup

Use **Backups** in the top bar to save a verified full snapshot to a signed-in Google Drive for desktop account. See [Google Drive backups](BACKUPS.md) for storage, upload status and restoration. Backups are manual and include PDFs and saved math sources.

**Export graph** downloads versioned JSON containing all graph records, pending and rejected proposals, passages, extraction artifacts, and revision history. Field encodings are documented in `docs/ARCHITECTURE.md`. It includes paper text and should be treated as part of your private research corpus. It excludes PDF bytes and credentials.

For a complete local backup, stop the service and copy the entire `~/Library/Application Support/Axiom/data/` directory. Restore that directory with the app stopped. The original checkout `data/` is a retained migration snapshot, not the active workspace. There is no JSON import UI yet. JSON exports are portable and inspectable; full application restore currently uses the directory backup. Do not copy a live SQLite file without its WAL or a proper SQLite backup.

## Development and verification

The integration tests require the optional PDF fixture; follow [examples/README.md](../examples/README.md) to download and verify it first. Development audit reports under `output/` are local artifacts and are excluded from Git.

```sh
# Terminal 1 — API
sh scripts/ops/run-local.sh --data-dir /private/tmp/axiom-development-data --port 8002

# Terminal 2 — React development server for that isolated backend
AXIOM_DEV_API_URL=http://127.0.0.1:8002 npm run dev

# Deterministic backend integration tests and frontend type/build check
npm test
npm run build
```

The installed service can be controlled with `"$HOME/Library/Application Support/Axiom/axiomctl" status|start|stop|restart|logs`. `sh scripts/ops/run-local.sh` is also available for manual use, but exits if the same workspace is already owned by the background service.

FastAPI's interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Both servers must remain bound to loopback. This is a single-user local application without authentication, collaboration, or Internet hosting support.
