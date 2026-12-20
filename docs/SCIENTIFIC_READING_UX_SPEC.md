# Axiom scientific reading and recall

**Product and UX specification · Draft v0.4 · Aligned with `DEC-002` ([DECISIONS.md](../PROJECT/DECISIONS.md)), [VISUALIZATION_SPEC.md](VISUALIZATION_SPEC.md) & [PROJECT/MILESTONES.md](../PROJECT/MILESTONES.md) · December 16, 2026**

## 1. Reader goal

A scientist opens a paper before a group meeting, months after reading it. Within two minutes they want to explain what the authors asked, how the evidence or proof leads to the conclusion, which assumptions matter, and where they had doubts. They should only need to open the PDF to check a specific detail.

The primary design decision (`DEC-002`) is to keep **Graph** (with the `DEC-001` cluster-gravity canvas) front and center as the default overview of an extracted paper alongside a contextual **Paper Brief** right rail (presenting the paper's key results, reasoning summaries, caveats, personal takeaway, and structured MCP agent handoff without blocking on review). **Read** and **Review** complete a low-overhead 3-tab shell.

This document proposes product behavior. It covers the reading workflow around the [existing user guide](USER_GUIDE.md), aligns with the [quantitative visualization specification](VISUALIZATION_SPEC.md), and maps to implementation milestones in [PROJECT/MILESTONES.md](../PROJECT/MILESTONES.md).

### Evidence and limits

The original UI walkthrough used an isolated local workspace, offline extraction, the [Hensen example](../examples/README.md), and a short mathematical proof at 1280 × 720. The observations below come from that session. A second pass inventoried 16 distinct local papers by file hash, examined selected sections of six additional papers, and ran fresh offline extraction on three of them in isolated workspaces. These were backend checks. The additional papers have yet to undergo the full browser walkthrough.

The sample concentrates on quantum science and algorithms. It tests differences in reasoning within that collection. Generalization to other disciplines, model-assisted extraction quality, and long-term recall remain open questions.

| Observed behavior | Consequence for a returning reader | Requirement |
| --- | --- | --- |
| The eight-page paper produced 30 nodes and 22 relationships and opened a review queue. | Reading starts with a decision about 30 items. | A1, R1 |
| Two links from the same experiment appeared as two prerequisites. A separate supporting item was titled “FIG.” | The reader could overcount evidence or miss its meaning. | A2 |
| The measured result had no recorded consequences. The conclusion linked to a statistical test elsewhere. | The reader must reconstruct a missing inference. | A2 |
| The graph appeared in a corner. Controls obscured a two-node path. Cards made the four-node proof legible. | Even short arguments require layout work. | G1 |
| Source navigation highlighted most of the abstract in a narrow PDF pane. | Finding the exact claim still requires scanning. | D1 |
| Switching papers retained split view but lost the selected result and its prerequisites. | The reader loses the question they were pursuing. | M1 |

### What changes across papers

These counts describe one offline run per paper. They exclude the document node and source attribution links. Use them to size the interface. A high link count says nothing about whether the links are correct.

| Paper | Content nodes | Scientific links | Implication for the interface |
| --- | ---: | ---: | --- |
| Biswas et al. | 45 | 11 | All 11 links were support links. Keep unlinked methods and evidence discoverable alongside linked claims. |
| Wu and Yang | 68 | 53 | 15 theorem and 22 proof nodes make scanning by identifier and resource trade-off important. |
| Balasubramanian et al. | 107 | 54 | 33 proofs and 24 lemmas call for focusing on one proof route while retaining the alternatives. |

## 2. Navigation and reader journeys

Keep **three primary destinations** (`Graph`, `Read`, `Review`) within a paper, preserving Axiom's collapsible workspace sidebar (`WorkspaceSidebar`), collapsible inner `PaperOutline`, and right contextual rail (**Paper Brief** by default when no node is selected, switching to **Inspector** on node selection). Provide keyboard access, visible focus, and text labels for essential actions. Do not add a PDF Region Box crop tool — graph neighborhood spotlighting and passage anchors carry structural navigation.

| Surface | First thing visible | Further actions |
| --- | --- | --- |
| **Graph** *(default tab)* | Interactive graph (`Cards` for small paths, `Flow`/`Hub` cluster canvas, docked controls) | Filter, switch layout, trace neighborhoods, toggle **Split PDF** or **Inspect gaps** (`OfflineAnalysis`) |
| **Read** | Clean original paper at a comfortable width | Follow source links, highlight precision anchors, click **Back to Graph** |
| **Review** | Non-blocking bulk triage queue across proposed statements and links | Confirm, correct, reject, assess 3 independent dimensions (`R1`) |
| **Right Rail — Paper Brief / Inspector** *(contextual)* | **Paper Brief** (headline results, takeaway notes, resume spot, MCP context JSON); switches to **Inspector** when a node is selected | Inspect `1 prerequisite · N relationships`, **Why does this follow?**, jump to PDF, or launch **Visualization Workbench** |

**Pane budget & cross-feature placement (`1280 × 720`):** Keep exactly 3 primary tabs (`Graph | Read | Review`). `OfflineAnalysis` (Gaps) toggles inside **Graph** (*Gaps*) rather than a separate tab. The docked **Visualization Workbench** ([VISUALIZATION_SPEC.md](VISUALIZATION_SPEC.md)) launches inside the right contextual rail (or pop-out `?view=visualize`) without adding a 4th destination. At `≤ 1360px` (covering `1280 × 720`), auto-collapse `WorkspaceSidebar` first and temporarily hide `PaperOutline` when `Split PDF` (or an expanded Workbench) opens alongside the right rail, restoring it on close.

### First read

1. Open an unextracted paper. Offer **Read PDF** and **Extract knowledge**. Explain what extraction proposes. Show **Clear filters** only when a filter actually hides content.
2. After successful extraction, open **Graph** with **Paper Brief** open in the right rail and a non-blocking proposal status / **Review** count. Preserve immediate access to the PDF.
3. Inspect a claim, follow **Why does this follow?** or open its passage in **Read**, then return cleanly via **Back to Graph** (restoring the selected node and trail). Offer scratch/personal takeaway capture without requiring a review decision.
4. If extraction fails or yields no usable statements, keep **Read** available. Explain the failure or lack of coverage and offer retry and manual entry.

### Return visit

Open **Graph** with **Paper Brief** showing the short recap, the reader's own takeaway, unresolved questions, and **Resume investigation**. Describe the saved location in words, such as “Checking the proof of Theorem 3.6, Appendix B.” A direct link to a specific claim or passage takes precedence over the overview.

## 3. P0 — Make the argument readable and trustworthy

### A1. Argument overview

Start with the question or problem and a short answer to “What did this paper establish, and under what conditions?” When a paper has several results, show a browsable list of result titles with their distinguishing conditions. Let the reader choose one to expand. A survey, incomplete graph, or paper without an explicit conclusion can open on a topic outline with coverage gaps.

Choose the simplest presentation that preserves the reasoning for the selected result.

| Structure in the source | Default presentation | Meaning to preserve |
| --- | --- | --- |
| One argument | Short sequence of steps | Mark which steps are logical dependencies and which are reading order. |
| Joint premises | Branches converging on a result | State which premises are needed together. |
| Alternative proofs | Separate named routes | Show what each route establishes, including differences in strength. |
| Multiple regimes or algorithms | Comparison rows | Keep each guarantee attached to its assumptions, costs, and applicable range. |
| Multiple measurements | Claims grouped with methods and figures | Keep distinct observations and their interpretations traceable to the correct panels. |
| Incomplete structure | Linked groups and unplaced items | Show missing connections and allow navigation by source order. |

These views can coexist within one paper. Use three to seven visible steps as an initial reading budget for a focused path. Never omit a condition or force results into a sequence to meet that budget.

Every step needs a meaningful title, statement, origin, review state, and access to its source and graph neighborhood. Show assumptions and limitations where they apply. Readers can pin a result or change reading order without changing scientific links.

**Acceptance criteria**

- Identify the main result or available result families without reviewing suggestions or manipulating the canvas.
- Expanding a step preserves the parent argument. Returning from a passage restores the chosen branch, result, and expanded step.
- Label inferred groupings and unknown relationships. Never infer joint necessity or alternative sufficiency solely from several incoming arrows.
- Pass the contrasting cases in Section 6, including the distinction between joint premises and alternative proofs.

### A2. Explain and count dependencies accurately

Distinguish statements from the relationships between them. Group links by source statement, target statement, and direction. Preserve all relationship types, individual review states, and source anchors. Keep distinct experiments and theorem variants separate even when their titles match. Preserve repeated mentions of a result as source locations with roles such as statement, proof, or application. Treat uncertain identity as a proposed match. Scope identifiers to the paper and version.

For each link, **Why does this follow?** opens the premise, conclusion, relationship, available justification, conditions, and supporting passage. Distinguish author statements, Axiom inferences, and reader interpretations. If no justification is recorded, say so and offer to inspect the source or add a note.

**Acceptance criteria**

- A single premise with two links to one result reads “1 prerequisite · 2 relationships.” Both relationship labels remain inspectable.
- A fragment such as “FIG.” is flagged for review. Show a figure identifier and caption if available, otherwise a page reference and an explicit incomplete label.
- A missing link displays “No connection recorded” with a way to investigate. Any suggested bridge remains visibly provisional until reviewed.
- The interface distinguishes empirical support, logical implication, methodological dependence, and contradiction. A p-value is never described as the probability that the null hypothesis is true.

**Implementation split (`W-01` vs. `W-02`/`W-08`):** **P0-UI (`W-01`)** ships over existing graph data with zero schema migration — building one shared frontend dependency-projection module (`argumentProjection`) reused by Visualization's Proof Dependency Spine ([VISUALIZATION_SPEC.md](VISUALIZATION_SPEC.md) §3.2) — while **P0-Schema/Extraction (`W-02`/`W-08`)** adds structured anchor `role`/`precision` and premise-group / alternative-route metadata.

### G1. Graph layout and visual hierarchy

Default to Cards for small paths such as the four-node proof. Keep Flow, Hub, Grid, and Cards available in Explore. Fit and center the graph within the space left after allocating panels and controls. Preserve intentional manual zoom and pan when unrelated content changes.

Dock controls outside the drawing area. Collapse secondary navigation before sacrificing readability. Use the existing muted green palette, stronger text contrast, and larger scientific statements than metadata (while quantitative plots, regime atlases, and equation anatomy inside the Visualization Workbench use colorblind-safe Okabe–Ito encodings paired with patterns/symbols). Pair color with text or symbols. Offer a full-screen graph and a keyboard-navigable outline.

**Acceptance criteria**

- At 1280 × 720 and 1440 × 900, test a two-node path, the four-card proof, a figure-led paper, and a graph with over 100 content nodes. Repeat with details and split PDF open and closed.
- Both nodes and their connecting label remain visible on the two-node path. All four proof cards are readable without manual zoom in full-width Explore.
- No toolbar covers a selected node, edge label, or action. Closing a panel returns its space to the active content.
- When fitting everything would make text illegible, show a focused path and the visible count, with an explicit way to see the whole graph.

## 4. P1 — Support reading and personal understanding

### R1. Separate scientific judgment from review

Track three independent dimensions. Keep existing assessments and review history when introducing the new labels.

| Dimension | Suggested choices | Meaning |
| --- | --- | --- |
| Extraction accuracy | Proposed, confirmed, corrected, rejected | Does this represent the source faithfully? |
| Scientific assessment | Unassessed, supported, questionable, disputed | How does the reader judge the argument? |
| Personal understanding | Unfamiliar, understood, revisit | Does the reader want to study it again? |

**Acceptance criteria** — A scientist can confirm a faithful extraction, dispute its scientific interpretation, and mark it understood. Changing any one dimension leaves the others unchanged. Reading, exploring, and taking notes require zero mandatory review actions. `W-02` maps existing `Evaluations` backward-compatibly into `R1`; `R1` is strictly orthogonal to visualization `review_state`/`epistemic` badges, and changing `R1` assessments or personal notes alone never marks saved visualizations stale.

### D1. Read and verify in context

Give the PDF most of the reading width. Provide zoom, fit-to-width, and an optional argument outline that follows the current passage. When space is tight, offer a focused source view with **Back to argument**.

Highlight the smallest reliable passage. Support equation, figure, and caption anchors. If only the page or paragraph is known, indicate that precision explicitly. Text selection should offer **Important result**, **Assumption**, **Why is this true?**, **Connect**, **I disagree**, and **Remember this**.

**Acceptance criteria** — Opening a measurement, figure panel, or theorem reaches its source. Where statement and proof are distant, offer separate jumps to both. A coarse highlight is labeled as such. Returning restores the original selection and scroll position. A note created from a selection retains its page and quoted context.

### D2. Adapt the outline to the paper

| Paper type | Suggested outline and filters |
| --- | --- |
| Theoretical | Definitions, assumptions, approximations, lemmas, derivations, results, validity |
| Experimental | Hypotheses, design, controls, measurements, evidence, statistics, limitations |
| Computational | Problem, model, algorithm, implementation, benchmarks, convergence, limitations |

**Acceptance criteria** — Use these as optional section-level filters. A sensing paper may consist of upper and lower bounds, and an algorithm paper may include empirical benchmarks. Offer a manual override and an all-types option for mixed papers. Changing the outline preserves stored node types, links, notes, and source anchors.

### M1. Resume an investigation

Maintain a separate last meaningful location per paper in SQLite (`W-02`, included in encrypted backups), including the selected result, proof route or comparison row, dependency direction and path, layout, zoom, pan, expanded steps, PDF page and position, any active Visualization Workbench item/modality, and active question. Preserve it when switching papers or restarting Axiom. Opening the recap alone must not erase it.

**Acceptance criteria** — Open a theorem’s appendix proof in split PDF, switch to a figure in another paper, then return. One **Resume investigation** action restores the theorem, proof branch, and appendix position. Repeat after restart. If re-extraction removed the claim, restore the nearest reliable passage, explain what changed, and preserve the reader's note.

### M2. Personal memory card and timed recaps

Offer six optional prompts in Notes. Show the reader's saved takeaway prominently on return.

- What is the paper saying in my own words?
- What is the clever step?
- What must be true for it to work?
- What remains unconvincing?
- Why did I read this paper?
- How could I use it?

Provide **Remind me** with three levels of detail.

| Reading budget | Include |
| --- | --- |
| 30 seconds | Selected result, central insight, decisive caveat |
| 2 minutes | Reasoning chain, evidence, assumptions, my takeaway |
| 5 minutes | Detailed dependencies, equations, limitations, personal notes and open questions |

**Acceptance criteria** — Readers can skip prompts, save partial answers locally, and reopen them after restart. Suggestions are labeled and source-linked. Regenerating a recap or re-extracting the paper never overwrites personal text. Each recap can expand in place without losing the reader's position. Even the shortest recap must retain the condition that distinguishes one guarantee from another. Allow a reader to save takeaways per result as well as per paper.

## 5. P2 — Practice and compare

### M3. Active recall

Offer an optional exercise that hides one reasoning step or asks why a method was necessary. Ask why a measurement was needed, which assumption a proof uses, or what resource cost changes between two algorithms. Reveal the explanation and source on request. Allow **Remembered**, **Partially**, or **Revisit**. Offer optional spaced review.

**Acceptance criteria** — The answer stays hidden until revealed. Practice uses reviewed or reader-selected material. Ratings affect personal recall only. Scheduling is opt-in.

### C1. Cross-paper comparison

Let readers choose papers and compare their questions, assumptions, methods, results, and limitations side by side. Link each entry to its original context. Allow a reader to save a comparison note.

**Acceptance criteria** — Preserve units, definitions, and regimes of validity. Flag missing information and differences in scope before suggesting that results agree or conflict. Keep proposed comparisons distinct from reader-confirmed links.

## 6. Reference cases for acceptance testing

Use the arXiv versions and one-based PDF page numbers below to locate the relevant passages. These are target behaviors based on the papers. The extraction counts above do not establish that Axiom already recovers these structures.

### Joint requirements and alternative proofs

- **Short proof fixture** — Boundedness above and monotone increase feed one convergence proof. Show both lemmas as jointly used. Removing a premise should expose an incomplete route.
- **Balasubramanian, Li and Harrow**, *Exponential speedups for quantum walks in random hierarchical graphs* (arXiv 2307.15062v1, pp. 19–22). From the traversal argument, follow the spectral gap requirement. Offer the Dyson singularity route and exact inversion separately. Preserve the tight estimate versus lower bound distinction. Fail if the reader must traverse both proofs in sequence or if both appear to establish tightness.

### Long-range proofs and repeated statements

- **Jennings et al.**, *Quantum algorithms for general nonlinear dynamics based on the Carleman embedding* (arXiv 2509.07155v3, 151 pages). Find Theorem 3.6 by number. Distinguish the summary on p. 7, the stable-system error bound on p. 22, and the proof in Appendix B on pp. 77–82. Return from the general case to the theorem with its hypotheses visible. Keep the other dynamical regimes independently accessible.
- **Wu and Yang**, *Exponential quantum advantages for decoded quantum interferometry in the streaming setting* (arXiv 2610.01902v2, pp. 5, 20, 24). Theorem 1.6 appears in the results and again before its proof. Show one result with separate anchors when identity is confirmed. Preserve Theorem 1.5 as a distinct result.

### Conditional results and comparisons

For **Wu and Yang**, test the following compact comparison. Keep the full parameter restrictions on q and ℓ available in the expanded statements on p. 5.

| Result | Approximation ratio | Passes and space | Postprocessing |
| --- | --- | --- | --- |
| Theorem 1.5 | Fixed α between 0 and (2 + √3)/4, exclusive | One pass, O(qℓ log q) | Polynomial |
| Theorem 1.6 | Fixed α between 0 and 1, exclusive | One pass, O(qℓ log q) | Exponential |

A recap fails if it combines the stronger approximation range with the faster postprocessing guarantee.

- **Bravyi et al.**, *Noise-induced quantum advantage in nonlinear differential equations* (arXiv 2612.04638v1, p. 1). Compare the noise-free observable and noisy expectation under the stated succinct input model. Preserve PP-hard versus BQP-complete and the complexity assumptions behind the advantage claim. Fail if the recap confuses noise in the mathematical problem with hardware errors.
- **Park and Oh**, *Exponential Quantum Advantage in Stationary Signal Sensing* (arXiv 2610.14424v1, pp. 4–8 and 11). Display acquisition time as the resource. Keep the entanglement-assisted upper bound and restricted idler-free lower bounds attached to their respective probe models. Link to the different appendix proofs. Fail if the word “sensing” alone triggers an experimental results template.

### Experimental evidence

- **Biswas et al.**, *Quantum sensing with a spin ensemble in a van der Waals material* (arXiv 2509.08984v2, Figs. 3–4, pp. 5–6). From magnetic versus electric noise sensing, locate the field orientations in Fig. 3a and the measurement sequence in Fig. 3b. Keep the spectrum reconstruction in Fig. 4 separately addressable. If only the caption is located, label that precision. Do not claim a panel-level match.
- **Hensen et al.**, [bundled Bell test](../examples/README.md), p. 1. Recover the bound S ≤ 2, the two design choices addressing different loopholes, the reported 245 trials and S = 2.42 ± 0.20, and the null test with p = 0.039. Separate observation from statistical interpretation. Count the experiment once even when it has two link roles. Mark a missing inference explicitly.

## 7. Validation and release decisions

Treat P0 as the first release milestone. Verify its layout and scientific integrity criteria with fixed example graphs, then run the same journeys on fresh offline extraction to expose extraction errors separately. Test model-assisted results independently when available.

Before tuning on the reference cases, reserve unseen papers for a separate check. Include at least one long multi-result paper and one paper outside quantum science. Have a reader identify the correct structure, critical qualifiers, and source locations before running extraction. Report failures by reasoning pattern and paper. Do not use author names, titles, arXiv identifiers, or expected node counts as layout rules.

For a recall study, give researchers comparable unfamiliar papers using Axiom and their usual PDF workflow. Counterbalance paper assignment and reading order. After one week, ask for an unaided explanation, then allow the assigned tool for reconstruction with the PDF closed. Finally, permit source lookup. Record initial reading and review time to capture any extra preparation cost.

Score the question, results, dependency structure, assumptions, evidence or proof, and limitations against a reference outline prepared by a domain reader. Record unsupported inferences separately. Report unaided recall and tool-assisted reconstruction separately.

| Proposed usability target | Measurement |
| --- | --- |
| Main idea in under 30 seconds | From reopening to accurately stating the question and principal finding |
| Argument in under 2 minutes | From reopening to explaining one selected result, its dependencies, and essential assumptions |
| Source in under 10 seconds | From selecting a claim to identifying its supporting passage |
| One action to resume | From the paper overview to the saved investigation |
| Zero mandatory review actions | From completed extraction to reading the argument |

These are design targets. Establish a baseline and report accuracy alongside timing before claiming an improvement in scientific recall.
