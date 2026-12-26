# AgentFlow architecture

## Execution boundaries

The original graph was prepare → agent ⇄ tools → finalize. The new graph keeps those nodes, adds routing after preparation and runs a verifier before finalization. Commands and model tool calls use the same middleware and cancellation path.

```mermaid
flowchart TB
  Chat[ChatWorkspace / ExecutionPanel] <-->|REST and SSE| GW[FastAPI Gateway]
  GW <-->|commands and events| Bus[InMemoryEventBus or RedisEventBus]
  Bus <--> Engine[EngineRuntime per-thread lock]
  Engine --> Prepare --> Router
  Router -->|explicit command| Lead
  Router -->|single or team| Lead
  Router -->|missing input| Lead
  Lead -->|tool calls| Tools[MiddlewareChain and registry]
  Tools -->|clarification| Pause[Checkpoint interrupt]
  Pause -->|resume| Tools
  Tools -->|batch| Pool[SubagentManager]
  Pool --> Worker1[Structure / researcher]
  Pool --> Worker2[Evidence / analyst]
  Tools --> Lead
  Lead -->|answer| Verify
  Verify -->|bounded read retry| Tools
  Verify -->|pass or partial| Finalize
  Engine --> Trace[TraceStore]
  GW --> Trace
```

[EngineRuntime](../backend/agentflow/engine/runner.py) owns the command worker, per-thread serialization, lifecycle and persistence. Each invocation compiles a [StateGraph](../backend/agentflow/engine/graph.py) with a run-scoped registry. The middleware order is dangling call repair, memory, skills, planning, compression, loop detection and clarification. Existing MCP servers and skill metadata are loaded through their registries. Subagents run in the existing worker pool with a semaphore and profile-specific tool filtering. They cannot recursively dispatch or interrupt.

The [router](../backend/agentflow/engine/routing.py) uses explicit syntax, intent words, goal count, ordering and budgets. Its confidence and token budget are heuristic, not calibrated probabilities or billing measurements. The configured profile is preserved. The lead can request dispatch when allowed. Router exceptions fall back to a single lead. Invalid model configuration fails visibly rather than silently switching providers. Explicit /deep uses two tool-free reviewers when allowed. Both receive a bounded excerpt of the same report. Mock demonstrates their scheduling only.

The [verifier](../backend/agentflow/engine/verification.py) checks tool outcomes, JSON, arithmetic, artifacts, required sections and source ranges. It can remove JSON fences, normalize a virtual path or retry selected transient reads. Successful writes are not replayed for repair. An unresolved check can yield a partial result. Existence of a line does not verify a claim about it. Structural checks are not an independent semantic grader.

## Repository and document evidence

```mermaid
flowchart LR
  URL[Public owner/repo] --> Meta[Resolve SHA]
  Meta --> Tree[Tree and immutable blobs]
  Tree --> Parse[Python AST / JS and TS candidates]
  Parse --> Report[Report + links]
  Report --> Index[(Knowledge SQLite)]
  Upload[Document upload] --> Split[Sections and source chunks] --> Index
  Index --> BM[BM25]
  Index --> Dense[Local LSA]
  Dense --> RRF[Reciprocal rank fusion]
  BM --> RRF
  RRF --> Rank[Optional coverage rerank]
  Rank --> Hits[Deduplication and citations]
```

The [source service](../backend/agentflow/github/service.py) reads public data without credentials or redirects. At most 22 requests, four simultaneous requests, 40 seconds and 5 MB of response data are allowed. It examines up to 10,000 tree entries and selects up to one README, three configs and ten code files, with up to nine path components and 96,000 bytes per file. Missing files and unavailable activity are reported. Commits and issues are time-dependent metadata. No repository code is installed or executed. Treat links and excerpts as untrusted. A same-owner, same-repository snapshot is keyed by SHA. Unchanged blobs can be reused. Delete a partial snapshot to retry it.

The [index](../backend/agentflow/rag/store.py) stores text and line-preserving chunks separately from chat memory. The uploader limits each file to 2 MiB. Text PDFs are parsed in a timed subprocess. DOCX extraction uses a bounded XML member. No OCR is included. Reuploading a filename replaces its contents. A hash avoids redundant indexing. The retrieval path computes BM25 and a local TF-IDF projection over 3–512 chunks when rank permits. It requires lexical overlap, uses RRF with constant 60 and falls back to BM25 when dense retrieval is unavailable. Scores across methods are not comparable. The [retrieval results](../evals/retrieval/results.json) measure file and line location on one repository.

## Persistence and operations

| Store | Responsibility |
|---|---|
| ThreadStore | Thread ownership labels, title and lifecycle |
| MemoryStore | Extracted preferences and longer-lived context |
| CheckpointerManager | LangGraph conversation state and interrupts |
| Knowledge index | Uploaded files and immutable repository snapshots |
| TraceStore | Terminal run metadata and a bounded span history |

SQLite is the embedded default. PostgreSQL supports threads, memory, checkpoints and traces in distributed mode. Knowledge requires a shared local volume for SQLite. Additive initialization preserves existing state. The trace reducer consumes the same AgentEvent objects as SSE without persisting content, arguments or error text. A terminal write stores up to 512 spans per run. Crashes before the write can lose the trace. Failed writes are logged and do not fail the task. Writes expire entries older than 30 days. The UI requests at most 500 recent runs. First token measures the first visible output event, including direct tool responses.

Set execution strategy and limits in [config.example.yaml](../backend/config.example.yaml). The default is verified. Tool and worker counters are shared during a run. Token and cost caps gate subsequent observed calls. Already-running calls can exceed them. Prices are per million tokens by model ID and require a source and date. Without reliable provider usage, values remain unknown. The monitor covers lead and worker inference. Memory extraction and summarization are auxiliary calls excluded from reported usage and disabled when a token or cost cap is set. Direct commands skip memory extraction. A clarification resume is a new run with its own counters.

For normal local operation, start `agentflow-gateway --host 127.0.0.1` from backend and `npm run dev -- --host 127.0.0.1` from frontend. Use AGENTFLOW_CONFIG_PATH for a private YAML file and the profile's environment variable for its key. The demo launcher uses isolated data and default settings. Never expose the local sandbox, an unauthenticated gateway, uploaded data or a Docker socket to untrusted clients. Model, search and MCP integrations may transmit content to configured services. See [distributed validation](distributed.md).

## Reproduce UI checks

Run `python demo.py --offline --port 8014 --ui 5184` in a clean checkout. From frontend run `npx playwright install chromium --only-shell`, then `node smoke.mjs` and `node showcase.mjs`. Set SHOTS to a scratch directory for screenshots. The product test creates a thread and a knowledge collection. To test a deployed project, set PAGES_URL to its full HTTPS URL with a trailing slash. Rebuild the portable exhibit with `python scripts/showcase.py` at the repository root. The recorded trace and redacted source report are inputs, independent of the current machine.
