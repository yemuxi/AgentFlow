# AgentFlow

**Adaptive Multi-Agent Orchestration and Intelligent Code Repository Analysis Platform**

[![CI](https://github.com/yemuxi/AgentFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/yemuxi/AgentFlow/actions/workflows/ci.yml)
[![MIT](https://img.shields.io/badge/license-MIT-15836b)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.11%2B-3572a5)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178c6)
![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-146754)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ed)

[简体中文](README.md) · [English](README_zh.md) · **[Interactive demo](https://yemuxi.github.io/AgentFlow/)** · [Offline exhibit](docs/index.html) · [Benchmark](evals/reports/mock/report.md)

Run `/deep yemuxi/AgentFlow` to inspect entry points, imports and call sites. Follow a citation to the exact revision, query the indexed source, or open the run monitor to inspect parallel work, failures and retries.

[![AgentFlow · Offline replay](docs/images/showcase.png)](https://yemuxi.github.io/AgentFlow/)

> The static demo replays a recorded Mock run on real Git objects. Switch languages, step through the trace and inspect the underlying data without an API key.

## From question to evidence

![AgentFlow workspace](docs/images/workspace.png)

The [repository report](docs/showcase/report.md) covers 14 files at AgentFlow revision `3bb413e`. Structure and evidence reviewers share the same sample. Mock exercises dispatch while static parsers supply the source locations.

| Capability | Implementation and scope |
|---|---|
| [Evaluation](evals/README.md) | 150 test tasks, five development tasks, four policies. Resume by fingerprint and export JSON, CSV, Markdown and SVG. |
| [Routing](backend/agentflow/engine/routing.py) | Explicit commands, goals, dependencies and budgets guide tool, single-agent, multi-agent and clarification paths. |
| [GitHub](backend/agentflow/github/) | Read-only public samples, Python AST and JS/TS lexical analysis. Export HTML or Markdown and reuse the revision index. |
| [RAG](backend/agentflow/rag/) | Section, function and line chunks with BM25 and local LSA. Ingest PDF, DOCX, Markdown, TXT, CSV, JSON and code. |
| [Verification](backend/agentflow/engine/verification.py) | Check formats, calculations, tool outcomes, artifacts and source ranges. Repair paths and fenced JSON with bounded read-only retries. |
| [Observability](backend/agentflow/observability/) | Keep 30 days of redacted traces, filter by model, task, role, status and strategy, and inspect timings, usage and estimated cost. |

## Quick start

Use a full Git clone, Python 3.11+, Node.js 22 and Git. From the repository root run the following commands.

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux / macOS
# source .venv/bin/activate
python -m pip install -e "./backend[dev]"
npm ci --prefix frontend
python demo.py --offline
```

Open the [local workspace](http://127.0.0.1:5173). After installing dependencies, try the following flows offline.

1. Click **Deep analysis** and press Enter. Offline deep analysis uses only the pinned AgentFlow revision. Start `python demo.py` for public GitHub access, then try `/github pallets/flask` or `/deep pallets/flask`.
2. In **Knowledge base**, choose a repository or create a collection and upload a file. Search for `EngineRuntime`, then select **Preview** for evidence or **Ask in chat** to issue `/kb <base_id> <query>`.
3. Try `/calc (58+22)/4`, `/ls` or “research and compare two architectures”. In **Run monitor**, select a run, expand a tool span and export CSV.

<details><summary>Knowledge and monitoring screenshots</summary>

![Knowledge](docs/images/knowledge.png)
![Trace viewer](docs/images/monitor.png)

</details>

## Measured results

![MOCK benchmark](evals/reports/mock/comparison.svg)

2026-12-26 UTC on Windows, Python 3.11.5, `agentflow-demo-v1`. Each policy ran the same 150 tasks once. Passing requires the answer, required tools and any applicable worker or citation checks.

| Policy | Passed | Exact tool set | Mean ms | P95 ms | Calls/run |
|---|---:|---:|---:|---:|---:|
| single | 56/150 | 42.7% | 70.3 | 134.9 | 1.27 |
| fixed | 62/150 | 22.7% | 92.9 | 162.2 | 2.62 |
| adaptive | 62/150 | 42.7% | 79.1 | 174.8 | 1.67 |
| verified | 70/150 | 42.7% | 79.1 | 172.1 | 1.71 |

Adaptive matched fixed on passes and used fewer tools, with a higher P95. Repair recovered eight cases with no regressions. Single cannot satisfy mandatory two-worker tasks. Answer-only accuracy was 41.3% for all three uncorrected policies. Mock failed all 12 natural-language citation tasks. Token usage and cost are unknown. Real-model quality remains untested.

The [offline retrieval test](evals/retrieval/results.json) used 269 chunks and 20 labeled queries. Recall@5 was 85% for BM25, 85% for LSA, 90% for RRF and 85% with coverage reranking. The gap is one query. Reranking is off by default.

## Architecture and deployment

```mermaid
flowchart LR
  UI[React + SSE] <--> API[FastAPI]
  API <--> Bus[Memory / Redis]
  Bus <--> R[EngineRuntime]
  R --> P[Prepare] --> D{Router}
  D --> L[Lead / direct command]
  L <--> T[Tools + middleware]
  T --> W[SubagentManager]
  T --> K[GitHub + RAG]
  L --> V{Verifier}
  V -->|read-only retry| T
  V --> F[Finalize]
  R --> S[Checkpoints + traces]
```

The UI lives in `frontend/src` and the runtime, gateway and tools in `backend/agentflow`. The demo launcher defaults to Mock. Standard services use the [example configuration](backend/config.example.yaml) and environment variables for OpenAI-compatible providers, MCP, Skills, memory and resume. Use `docker compose up --build` for the full development stack. See [architecture](docs/architecture.md) and [distributed validation](docs/distributed.md).

## Tests and reproduction

```bash
python -m ruff check backend/agentflow backend/tests
python -m pytest backend/tests evals -q
npm run build --prefix frontend
python -m evals --smoke
python -m evals --export evals/reports/mock
python -m evals.retrieval.benchmark
python scripts/showcase.py
python scripts/validate.py
```

See the [evaluation protocol](evals/README.md). Retrieval covers sampled files only. JS/TS call relationships are inferred. Anonymous GitHub calls can be rate-limited. Verification cannot guarantee factual answers. User labels partition data without authentication. Add access controls before deployment. Planned work includes broader cross-repository labels, live model cost studies and deeper parsing.

[MIT](LICENSE)
