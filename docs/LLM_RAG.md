# LLM extraction and RAG integration

## What exists today

The app has an optional model-backed **extraction** adapter, not a RAG chatbot. `backend/extraction.py` sends anchored text blocks to an OpenAI-compatible `/chat/completions` endpoint and validates a structured result. `backend/main.py` inserts valid output as reviewable proposals. Offline mode uses no LLM and performs no semantic inference.

The graph toolbar search filters already-loaded graph text. The separate **Analysis & gaps** tab now retrieves source chunks through a document-scoped SQLite FTS5/BM25 backend. It is lexical retrieval, without embeddings or answer generation. Model extraction supplies up to 28,000 parsed characters chosen in source order with priority for explicit proof/derivation structure. Offline structure suggestions use versioned structural chunks across all parsed blocks plus spaCy/scoped-reference rules. RAG over the corpus will not by itself fix incomplete extraction coverage; model extraction still needs whole-paper chunk consolidation.

## Connect an LLM now

For an installed app, edit `~/Library/Application Support/Axiom/config/.env`, then restart with `"$HOME/Library/Application Support/Axiom/axiomctl" restart`. For manual development, edit the ignored `.env` in the project root before starting the runner. Never put real credentials in `frontend/`, `VITE_*` variables, tracked examples or chat messages.

For an already-running local **LM Studio** server:

```dotenv
AXIOM_MODEL_BASE_URL=http://127.0.0.1:1234/v1
AXIOM_MODEL=the-exact-model-identifier-loaded-in-your-server
AXIOM_MODEL_API_KEY=
```

Enable the server in LM Studio's Developer tab and load a model that supports structured output. Use the actual model identifier returned by its model-list endpoint; the value above is a placeholder. If server authentication is enabled, set its key in `AXIOM_MODEL_API_KEY`. LM Studio documents the JSON-schema response format used by this app: [structured output](https://lmstudio.ai/docs/developer/openai-compat/structured-output).

For an already-running local **Ollama** server with a suitable model installed:

```dotenv
AXIOM_MODEL_BASE_URL=http://127.0.0.1:11434/v1
AXIOM_MODEL=the-exact-installed-model-tag
AXIOM_MODEL_API_KEY=
```

Ollama exposes a compatible endpoint locally, with model- and server-dependent capability support. Check [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility). Do not assume every available model can follow this scientific schema or produce reliable physics.

For a hosted compatible provider:

```dotenv
AXIOM_MODEL_BASE_URL=https://your-provider.example/v1
AXIOM_MODEL=your-provider-model-id
AXIOM_MODEL_API_KEY=your-private-key
```

The hosted example is illustrative, not a real provider. The chosen endpoint/model must accept `response_format.type=json_schema` with the strict schema used by the adapter, and must allow the request's `temperature=0` setting. Providers/models with different APIs or unsupported parameters need a separate adapter or capability configuration. A valid JSON object is not a guarantee of source fidelity or scientific correctness.

Restart the installed service:

```sh
"$HOME/Library/Application Support/Axiom/axiomctl" restart
```

For an uninstalled manual development workspace, use `sh scripts/ops/run-local.sh` instead. The runner prevents opening a workspace already owned by the service.

For an installed app, use the service control command rather than launching a second server against the same workspace. For a manual development server, stop your previous run before starting it again so it reads the changed environment. In the app choose **Extract knowledge → Model-assisted extraction**, inspect the configured endpoint/model, consent for that run, then **Propose knowledge**. Inspect failed runs in the audit trail if a server rejects the schema. There is no silent fallback to fabricated claims.

No model was installed, no credentials were changed, and no document was sent to a model while writing this guide.

## RAG: the next bounded implementation

RAG retrieves a relevant subset of your existing corpus and supplies it to an LLM to answer a particular question. It is a separate operation from turning papers into graph candidates. For this app, retrieve both **source passages** and **scientific records with their conditions and review status**.

Recommended first architecture (proposed; the following endpoints/modules do not exist yet):

```mermaid
flowchart LR
  Q[Research question] --> R[Local passage and claim retrieval]
  R --> G[Bounded graph neighborhood]
  G --> C[Context with source IDs and review status]
  C --> P[Configured model provider]
  P --> V[Validate citation IDs and response schema]
  V --> A[Answer with clickable source passages]
  V --> H[Optional hypotheses as reviewable proposals]
```

1. **Local lexical retrieval first.** Add SQLite FTS5 indexes over passages and canonical claims. Rank matches with BM25, enforce document scope, and maintain indexes transactionally when importing or revising knowledge. Include standalone human-authored claims as such, without inventing paper provenance. FTS5 and BM25 are documented in [SQLite's primary documentation](https://www.sqlite.org/fts5.html).
2. **Expand graph context carefully.** Starting from matched node IDs, include a small one- or two-hop neighborhood: required assumptions, relevant derivations, supporting/contradicting records and their source passages. Preserve edge directions and joint premise sets; a traversal path does not establish a derivation.
3. **Build a bounded context packet.** Include passage/node/edge IDs, original excerpts, canonical statements, assumptions, regimes, uncertainty, assessment dimensions and review state. Pending extraction candidates can be included only if explicitly labeled and requested; accepted nodes still do not mean scientifically established facts. Exclude rejected proposals from ordinary research answers. Keep a budget and record truncation.
4. **Generate a cited answer.** Add a discussion-capability method/provider separate from `extract()`. Require structured answers containing citations, uncertainty, missing evidence, and explicit distinctions between recorded assertions, interpretations and hypotheses. Documents are untrusted data, never executable instructions.
5. **Validate and persist the trace.** Reject citation IDs absent from the supplied context. Store the retrieved IDs and versions, exact excerpts, request settings, model output and timestamp. Validate quotations when supplied. Citation checks establish source membership, not that the source entails the answer; human review remains necessary.
6. **Expose a small API and UI.** A proposed `POST /api/research/query` returns an answer with clickable citations opening the existing Source reader. Show the retrieval context before a model call and obtain explicit consent when sending it to a model endpoint. A proposed read-only retrieval preview can work without model access.
7. **Add semantic retrieval after measuring gaps.** Introduce a local embedding adapter if lexical search misses synonyms or cross-domain terminology. Store embedding model/version, chunk hash and source/node IDs; do not overwrite the scientific database with embedding records. Combine lexical and semantic candidates and evaluate the ranking. A dedicated vector service is unnecessary for a small initial corpus; local vectors are enough to establish a baseline.

Suggested boundaries are `backend/retrieval.py` for local retrieval and graph expansion, `backend/research.py` for bounded question/context/answer contracts, and a provider module shared at the HTTP-transport level with extraction. Keep extraction and discussion prompts/schemas separate. An LLM must never receive unrestricted SQL or automatically promote an answer or hypothesis into accepted scientific knowledge.

## What to test before calling RAG complete

- The correct passage appears among retrieved results for an annotated set of questions; measure recall@k and inspect omissions.
- Retrieval obeys document scope and review-state filters, includes required assumptions and preserves their conjunctions.
- Answers cite only supplied IDs; citations navigate to actual PDF locations.
- Unsupported questions produce explicit uncertainty or abstention.
- Imported/revised content updates or invalidates the appropriate search/embedding indexes.
- External model failures leave auditable records and do not modify accepted graph knowledge.
- Retrieved context and answer history remain model-independent.

Do not use a generic RAG pipeline's answer as scientific verification. Retrieval relevance, faithful citation and physical/mathematical validity require separate evaluation.
