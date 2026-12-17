# AgentFlow

<p align="center">
  <strong>A Production-Grade Multi-Agent Collaborative Task Execution Platform Built on LangGraph</strong>
</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+"></a>
  <a href="https://github.com/langchain-ai/langgraph"><img src="https://img.shields.io/badge/LangGraph-Multi--Agent-1C3C3C?logo=langchain&logoColor=white" alt="LangGraph"></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-SSE%20Gateway-009688?logo=fastapi&logoColor=white" alt="FastAPI"></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React%2018-TypeScript%20%2B%20Tailwind-61DAFB?logo=react&logoColor=black" alt="React 18"></a>
  <a href="https://modelcontextprotocol.io/"><img src="https://img.shields.io/badge/MCP-Tool%20Bridge-6E40C9" alt="MCP"></a>
  <a href="#license"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License: MIT"></a>
</p>

<p align="center">
  <strong>English</strong> | <a href="./README_zh.md">简体中文</a>
</p>

---

**AgentFlow** is a full-stack, extensible multi-agent execution platform designed for complex research, data analysis, and structured report generation. Built on **LangGraph**, **FastAPI**, **React 18**, **MCP (Model Context Protocol)**, and **Progressive-Disclosure Skills**, AgentFlow runs seamlessly in both **Zero-Dependency Local Demo Mode** (SQLite + In-Memory EventBus + Built-in Mock LLM) and **Distributed Production Mode** (Nginx + FastAPI Gateway + Standalone Engine Workers + Redis Streams + PostgreSQL + Docker Sandbox).

---

## Architecture Overview

```mermaid
flowchart TB
    subgraph Client["Frontend Workspace (React 18 + TypeScript + Tailwind)"]
        UI["Chat & Execution Inspector / Artifact Preview / Platform Drawer"]
    end

    subgraph Edge["Reverse Proxy"]
        Nginx["Nginx (Static Assets + Unbuffered SSE Proxy)"]
    end

    subgraph GatewayLayer["FastAPI Gateway Plane"]
        REST["REST API (/api/threads, /api/threads/{id}/artifacts, /api/memories, /api/skills, /api/mcp)"]
        SSE["SSE Streaming (/api/threads/{id}/stream)"]
    end

    subgraph BusLayer["Decoupled EventBus"]
        Bus["InMemoryEventBus (Embedded) / RedisEventBus (Distributed Streams + Pub/Sub)"]
    end

    subgraph EngineLayer["LangGraph Execution Engine"]
        Lead["Lead Agent (StateGraph + Role-Routed LLM)"]
        MW["7-Stage Pluggable Middleware Pipeline\n(DanglingToolCallFix · MemoryInjection · SkillInjection · TaskPlanning · ContextCompression · LoopDetection · Clarification)"]
        Pool["Parallel Subagent Pool (ThreadPoolExecutor)\nResearcher · Analyst · General"]
        Tools["Unified Tool Layer\n(Sandbox · Web Search · MCP Bridge · Progressive Skills)"]
    end

    subgraph Storage["Persistence & Isolated Sandbox"]
        CP["LangGraph Checkpointer\n(SQLite WAL / PostgreSQL)"]
        Stores["ThreadStore & MemoryStore\n(+ Optional Redis Cache)"]
        SB["SandboxProvider (Local / Docker)\n/mnt/uploads · /mnt/workspace · /mnt/outputs"]
    end

    UI <-->|HTTP / SSE| Nginx
    Nginx <--> REST
    Nginx <--> SSE
    REST -->|EngineCommand| Bus
    SSE <---|AgentEvent| Bus
    Bus <--> Lead
    Lead <--> MW
    Lead <--> Pool
    Lead --> Tools
    Pool --> Tools
    Lead <--> CP
    REST <--> Stores
    Lead <--> Stores
    Tools <--> SB
    REST <--> SB
```

---

## Core Architectural Highlights

1. **Decoupled Three-Tier Architecture & Real-Time SSE Observability**
   - Strictly separates the **FastAPI Gateway** (HTTP/SSE control plane) from the **LangGraph Execution Engine** (compute plane) via an abstract `EventBus` (`InMemoryEventBus` for embedded mode, `RedisEventBus` for distributed mode).
   - Streams 13 canonical `AgentEvent` types (`run_started`, `token`, `thinking`, `plan_update`, `tool_start`, `tool_end`, `subagent_update`, `middleware_event`, `clarification_required`, `artifact_created`, `memory_updated`, `done`, `error`) with SSE keepalive pings and Nginx unbuffered proxy configuration.

2. **Lead-Subagent Hierarchical Parallel Orchestration**
   - The Lead Agent decomposes multi-step goals into tracked plans (`update_plan`) and concurrently dispatches specialized subagents (`researcher`, `analyst`, `general`) through a bounded `ThreadPoolExecutor` with configurable concurrency limits, per-subagent timeouts, and step budgets.
   - Each subagent runs in an isolated context and reports live status cards (`pending` → `running` → `completed` / `failed` / `timed_out`) directly to the UI.

3. **Composable 7-Stage Pluggable Middleware Pipeline**
   - **DanglingToolCallFix**: Automatically repairs orphaned tool calls after interrupted or aborted runs so message history remains valid for every LLM provider.
   - **MemoryInjection**: Injects relevant long-term user profiles, preferences, and facts before execution and triggers debounced asynchronous memory extraction after runs complete.
   - **SkillInjection**: Injects the compact progressive-disclosure skills catalog into the system prompt so full workflows are loaded only on demand.
   - **TaskPlanning**: Tracks dynamic plan step states (`update_plan`) and streams live plan progress to the frontend execution panel.
   - **ContextCompression**: Token-budget-aware history summarization (`tiktoken`) preserving recent turns while compacting older messages.
   - **LoopDetection**: Sliding-window tool invocation fingerprinting that warns on repeated calls and trips a circuit breaker before infinite loops waste tokens.
   - **Clarification**: Native LangGraph `interrupt()` pauses graph execution on ambiguous requests and resumes seamlessly from the exact checkpoint via `POST /api/threads/{thread_id}/resume`.

4. **Isolated Execution Sandbox & Secure Artifact Pipeline**
   - Unified `SandboxProvider` supporting zero-dependency `LocalSandbox` and containerized `DockerSandbox` (CPU quota, memory cap, network isolation, idle TTL cleanup).
   - Strict `VirtualPathMapper` isolates every thread into `/mnt/uploads`, `/mnt/workspace`, and `/mnt/outputs`, blocking `..` traversal, symlink escapes, NUL bytes, drive prefixes, and Windows reserved device names.
   - Gateway downloads enforce `X-Content-Type-Options: nosniff` and safe `Content-Disposition` (`inline` for safe previews like `.md/.json/.png`, forced `attachment` for active formats like `.html/.svg/.js` to prevent stored XSS).

5. **Dual-Mode Persistence & Durable Checkpointing**
   - **Embedded Local Mode**: SQLite with WAL mode and `busy_timeout` for LangGraph `AsyncSqliteSaver`, `ThreadStore`, and `MemoryStore`.
   - **Distributed Production Mode**: PostgreSQL (`AsyncPostgresSaver` + `psycopg_pool`) paired with Redis Streams and read-through memory caching.

6. **Dynamic MCP Tool Bridge & Progressive-Disclosure Skills**
   - **MCP Manager**: Connects to external or built-in MCP servers over `stdio`, `sse`, or `streamable_http` in dedicated per-server async tasks, automatically converting MCP JSON Schemas into LangChain `StructuredTool`s with hot-reload support.
   - **Skills Registry**: Scans `*/SKILL.md` (YAML frontmatter + Markdown instructions), injecting only compact metadata into the system prompt and loading full domain playbooks on demand via `load_skill(skill_name)`.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Agent Orchestration** | LangGraph, LangChain Core, `langchain-openai`, `tiktoken` |
| **Backend Gateway** | FastAPI, Uvicorn, `sse-starlette`, Pydantic v2, `httpx` |
| **Frontend Workspace** | React 18, TypeScript, Vite, Tailwind CSS, `react-markdown`, `lucide-react` |
| **Event Bus & Cache** | In-Memory Async Bus (local), Redis 7 Streams & Cache (distributed) |
| **Persistence** | SQLite (`aiosqlite`, WAL), PostgreSQL 16 (`psycopg`, `psycopg_pool`) |
| **Sandbox & Extensions** | Local Subprocess Sandbox, Docker SDK Sandbox, MCP Python SDK, YAML Skills |
| **DevOps & Quality** | Docker Compose, Nginx, Pytest (`pytest-asyncio`), Ruff, GitHub Actions |

---

## Quick Start

### Option A: Zero-Dependency Local Demo Mode (Recommended First Run)

Run the full platform locally in under 60 seconds — **no API keys, no Docker, no Redis, and no PostgreSQL required**.

#### 1. Start the Backend (Embedded Gateway + Engine)

```bash
cd backend
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# macOS / Linux
# source .venv/bin/activate

pip install -e ".[dev]"
agentflow-gateway --host 127.0.0.1 --port 8000
```

#### 2. Start the Frontend Dev Server

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** in your browser. The default `mock` profile is pre-configured and ready to demonstrate multi-agent planning, parallel subagents, sandbox report artifacts, Human-in-the-Loop clarification, and loop detection!

---

### Option B: Distributed Production Mode (Docker Compose)

Launches **Nginx**, **FastAPI Gateway**, **Standalone Engine Worker**, **Redis 7**, and **PostgreSQL 16** with shared workspace volumes:

```bash
# Optional: export a real model profile and API key before starting
# export AGENTFLOW_DEFAULT_MODEL_PROFILE=deepseek
# export DEEPSEEK_API_KEY=sk-...

docker compose up --build -d
```

Open **http://localhost** (or `http://localhost:${AGENTFLOW_HTTP_PORT}`).

To enable containerized Docker Sandbox mode (`AGENTFLOW_SANDBOX_MODE=docker`), build the sandbox image and launch with the optional `docker-compose.sandbox.yml` override (which mounts `/var/run/docker.sock` and a shared host workspace bind-mount for the gateway, engine, and sandbox containers):

```bash
docker compose --profile sandbox build sandbox-builder
AGENTFLOW_SANDBOX_MODE=docker docker compose -f docker-compose.yml -f docker-compose.sandbox.yml up --build -d
```

---

## Real LLM Configuration

Copy `backend/config.example.yaml` to `backend/config.yaml` (or configure via environment variables). AgentFlow supports any OpenAI-compatible API plus local Ollama models and per-role model routing (`lead`, `subagent`, `summarizer`, `memory`):

| Profile | Provider / Endpoint | Environment Variable | Default Model |
| --- | --- | --- | --- |
| `mock` | Built-in deterministic demo LLM | *(none required)* | `agentflow-demo-v1` |
| `deepseek` | `https://api.deepseek.com/v1` | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| `qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `DASHSCOPE_API_KEY` | `qwen-plus` |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `ollama` | `http://localhost:11434/v1` | `OLLAMA_API_KEY` (optional) | `qwen2.5:14b` |

Example switching to DeepSeek via environment variables:

```bash
export AGENTFLOW_DEFAULT_MODEL_PROFILE=deepseek
export DEEPSEEK_API_KEY="sk-your-deepseek-key"
agentflow-gateway --host 127.0.0.1 --port 8000
```

You can also override runtime topology with `AGENTFLOW_MODE` (`embedded` | `distributed`), `AGENTFLOW_SANDBOX_MODE` (`local` | `docker`), `AGENTFLOW_CHECKPOINTER_BACKEND` (`sqlite` | `postgres`), `AGENTFLOW_REDIS_ENABLED`, and `AGENTFLOW_CORS_ORIGINS`.

---

## Interactive Demo Prompts (`mock` Profile)

Try these built-in scenarios directly in the UI without any external API keys:

- **Multi-Agent Research & Artifact Generation**: `"Research and analyze AgentFlow multi-agent architecture and generate a report"` → triggers `update_plan` → `load_skill(deep-research)` → parallel `researcher` & `analyst` subagents → saves `/mnt/outputs/research_report.md` for live preview & download.
- **Human-in-the-Loop Clarification & Checkpoint Resume**: `"Help me clarify and design an architecture plan"` → triggers LangGraph `interrupt()` → renders an interactive clarification card → resumes seamlessly after you pick an option.
- **Loop Detection Circuit Breaker**: `"trigger_loop test"` → triggers `LoopDetectionMiddleware` sliding-window warning and circuit breaker recovery.

---

## API Overview

| Method & Path | Description |
| --- | --- |
| `GET /api/health` | Runtime health, mode, sandbox mode, checkpointer, default model profile |
| `GET /api/models` | Configured LLM profiles and credential/endpoint availability |
| `GET / POST /api/threads` | List or create conversation threads |
| `GET / DELETE /api/threads/{id}` | Fetch thread snapshot (messages, plan, clarification, recent events) or delete thread + sandbox |
| `POST /api/threads/{id}/runs` | Submit a new user turn to the Execution Engine (`202 Accepted`) |
| `POST /api/threads/{id}/resume` | Resume a paused Human-in-the-Loop clarification thread (`202 Accepted`) |
| `POST /api/threads/{id}/cancel` | Cancel an active run |
| `GET /api/threads/{id}/stream?replay=false` | Real-time SSE stream of `AgentEvent` messages (`ping=15s`) |
| `GET /api/threads/{id}/checkpoints` | Inspect persisted LangGraph checkpoint history |
| `GET /api/threads/{id}/artifacts` | List files in `/mnt/uploads`, `/mnt/outputs`, and `/mnt/workspace` |
| `POST /api/threads/{id}/uploads` | Secure multipart upload into `/mnt/uploads` (20 MiB limit, traversal-checked) |
| `GET /api/threads/{id}/artifacts/content?path=...` | Preview/download sandbox artifacts with XSS-safe `Content-Disposition` |
| `GET / POST /api/memories`, `DELETE /api/memories/{memory_id}` | Manage cross-thread long-term user memories |
| `GET /api/skills`, `POST /api/skills/{name}/toggle`, `POST /api/skills/reload` | Inspect, toggle, and hot-reload progressive-disclosure skills |
| `GET /api/mcp/servers`, `POST /api/mcp/reload` | Inspect connected MCP servers & tools, or hot-reload `mcp_config.json` |

---

## Running Tests & Linting

```bash
# Backend unit & end-to-end Gateway/SSE integration tests (zero API keys required)
cd backend
pytest -v
ruff check agentflow tests

# Frontend TypeScript typecheck & production build
cd ../frontend
npm run typecheck
npm run build
```

---

## License

This project is licensed under the **MIT License**.
