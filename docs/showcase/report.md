# yemuxi/AgentFlow
[3bb413eca7acf971216fdf82bea9044321f0f9fd](https://github.com/yemuxi/AgentFlow/commit/3bb413eca7acf971216fdf82bea9044321f0f9fd) · 2026-12-26T15:40:18+00:00
## Overview
Multi-Agent Collaborative Task Execution Platform built on LangGraph, FastAPI, SSE, MCP, Skills & Isolated Sandbox
★ 0 · Forks 0 · Open issues + PRs 0 · License MIT · Branch main
> Click \*\*Analyze GitHub repository\*\* in chat, replace the selected example and press Enter. Try \`/github microsoft/vscode\` or \`/github https://github.com/yemuxi/AgentFlow\`. Even the… · [README.md:29](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/README.md#L29-L29)
> The report links to recent commits, open issues, pull requests and issues labeled \`good first issue\`. It includes a README excerpt, root directories and language shares by byte cou… · [README.md:31](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/README.md#L31-L31)
## Stack
Python 74.2% · TypeScript 25.1% · CSS 0.5% · JavaScript 0.1% · HTML 0.1%
## Sampled tree
- [README.md:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/README.md#L1-L1) · source
- [docker-compose.yml:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/docker-compose.yml#L1-L1) · config
- [backend/pyproject.toml:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/pyproject.toml#L1-L1) · config
- [frontend/package.json:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/package.json#L1-L1) · config
- [frontend/src/main.tsx:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/main.tsx#L1-L1) · entry / core candidate
- [frontend/src/App.tsx:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L1-L1) · entry / core candidate
- [backend/agentflow/gateway/app.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L1-L1) · entry / core candidate
- [backend/agentflow/cli.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L1-L1) · entry / core candidate
- [backend/agentflow/engine/runner.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/runner.py#L1-L1) · entry / core candidate
- [backend/agentflow/engine/graph.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/graph.py#L1-L1) · entry / core candidate
- [backend/agentflow/mcp/manager.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/mcp/manager.py#L1-L1) · entry / core candidate
- [backend/agentflow/engine/subagents/manager.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/subagents/manager.py#L1-L1) · entry / core candidate
- [frontend/src/api/client.ts:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/api/client.ts#L1-L1) · entry / core candidate
- [backend/agentflow/\_\_init\_\_.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/__init__.py#L1-L1) · entry / core candidate
## Architecture
Static directory → module map
~~~text
frontend/src → main.tsx, App.tsx
backend/agentflow/gateway → app.py
backend/agentflow → cli.py, __init__.py
backend/agentflow/engine → runner.py, graph.py
backend/agentflow/mcp → manager.py
backend/agentflow/engine/subagents → manager.py
frontend/src/api → client.ts
~~~
## Dependencies
~~~text
frontend/src/main.tsx → react, react-dom/client, ./App, ./index.css
frontend/src/App.tsx → react, ./api/client, ./components/ChatWorkspace, ./components/ExecutionPanel, ./components/PlatformDrawer, ./components/Sidebar, ./hooks/use
backend/agentflow/gateway/app.py → __future__, logging, os, collections.abc, contextlib, fastapi, fastapi.middleware.cors, agentflow.config.settings, agentflow.engine.runner,
backend/agentflow/cli.py → __future__, argparse, asyncio, logging, os, sys, uvicorn, agentflow.config.settings, agentflow.engine.runner
backend/agentflow/engine/runner.py → __future__, asyncio, logging, signal, threading, weakref, collections, collections.abc, dataclasses, typing, uuid, langchain_core.messages,
backend/agentflow/engine/graph.py → __future__, asyncio, logging, threading, collections.abc, typing, uuid, langchain_core.language_models.chat_models, langchain_core.messages,
backend/agentflow/mcp/manager.py → __future__, asyncio, inspect, json, keyword, logging, os, re, sys, concurrent.futures, contextlib, dataclasses, pathlib, typing, httpx, lang
backend/agentflow/engine/subagents/manager.py → __future__, asyncio, logging, threading, time, collections, collections.abc, concurrent.futures, dataclasses, datetime, enum, typing, uuid,
frontend/src/api/client.ts → ../types
~~~
## Source
### frontend/src/main.tsx JS/TS lexical candidates
- [frontend/src/main.tsx:6](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/main.tsx#L6-L6) · rootEl
### frontend/src/App.tsx JS/TS lexical candidates
- [frontend/src/App.tsx:22](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L22-L22) · EMPTY\_ARTIFACTS
- [frontend/src/App.tsx:28](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L28-L28) · isAbortError
- [frontend/src/App.tsx:35](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L35-L35) · App
### backend/agentflow/gateway/app.py
- [backend/agentflow/gateway/app.py:36](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L36-L36) · create\_app Create and configure the AgentFlow FastAPI Gateway application.
- [backend/agentflow/gateway/app.py:54](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L54-L54) · lifespan
- [backend/agentflow/gateway/app.py:27](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L27-L27) · \_resolve\_cors\_origins Parse comma-separated \`AGENTFLOW\_CORS\_ORIGINS\` env var or return safe local defaults.
### backend/agentflow/cli.py
- [backend/agentflow/cli.py:25](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L25-L25) · run\_gateway Launch the AgentFlow FastAPI Gateway via Uvicorn.
- [backend/agentflow/cli.py:72](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L72-L72) · run\_engine Launch the standalone AgentFlow Engine worker \(distributed mode\).
- [backend/agentflow/cli.py:17](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L17-L17) · \_configure\_logging
### backend/agentflow/engine/runner.py
- [backend/agentflow/engine/runner.py:172](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/runner.py#L172-L172) · EngineRuntime Manages AgentFlow execution infrastructure, background command worker, and LangGraph runs.
- [backend/agentflow/engine/runner.py:241](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/runner.py#L241-L241) · start Initialize persistence, bus, MCP, and optionally start the command worker loop.
- [backend/agentflow/engine/runner.py:272](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/runner.py#L272-L272) · stop Stop command intake, cancel active/queued runs, and cleanly close all resources.
### backend/agentflow/engine/graph.py
- [backend/agentflow/engine/graph.py:136](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/graph.py#L136-L136) · build\_lead\_agent\_graph Compile the Lead Agent \`StateGraph\(AgentState\)\` with middleware hooks and streaming.
- [backend/agentflow/engine/graph.py:158](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/graph.py#L158-L158) · prepare\_node
- [backend/agentflow/engine/graph.py:170](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/graph.py#L170-L170) · agent\_node
### backend/agentflow/mcp/manager.py
- [backend/agentflow/mcp/manager.py:37](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/mcp/manager.py#L37-L37) · MCPServerConfig Configuration schema for a single MCP server entry in mcp\_config.json.
- [backend/agentflow/mcp/manager.py:51](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/mcp/manager.py#L51-L51) · MCPServerStatus Runtime connection state and discovered tool list for an MCP server.
- [backend/agentflow/mcp/manager.py:220](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/mcp/manager.py#L220-L220) · MCPManager Manages MCP server lifecycles in per-server owner tasks and bridges tools to LangChain.
### backend/agentflow/engine/subagents/manager.py
- [backend/agentflow/engine/subagents/manager.py:62](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/subagents/manager.py#L62-L62) · SubagentStatus Lifecycle status of an individual subagent execution.
- [backend/agentflow/engine/subagents/manager.py:83](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/subagents/manager.py#L83-L83) · SubagentTaskSpec Specification for one delegated subagent subtask.
- [backend/agentflow/engine/subagents/manager.py:99](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/subagents/manager.py#L99-L99) · SubagentRecord Observable execution record for a dispatched subagent.
### frontend/src/api/client.ts JS/TS lexical candidates
- [frontend/src/api/client.ts:22](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/api/client.ts#L22-L22) · API\_BASE
- [frontend/src/api/client.ts:24](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/api/client.ts#L24-L24) · ApiError
- [frontend/src/api/client.ts:36](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/api/client.ts#L36-L36) · FastApiErrorPayload
### backend/agentflow/\_\_init\_\_.py
No declarations identified.
## Calls
Syntactic sites only. Dynamic dispatch and JS/TS scopes are uncertain.
- [frontend/src/main.tsx:6](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/main.tsx#L6-L6) · rootEl → getElementById
- [frontend/src/main.tsx:8](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/main.tsx#L8-L8) · rootEl → Error
- [frontend/src/App.tsx:29](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L29-L29) · isAbortError → return
- [frontend/src/App.tsx:38](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L38-L38) · App → useState
- [backend/agentflow/gateway/app.py:29](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L29-L29) · \_resolve\_cors\_origins → strip
- [backend/agentflow/gateway/app.py:29](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L29-L29) · \_resolve\_cors\_origins → getenv
- [backend/agentflow/cli.py:18](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L18-L18) · \_configure\_logging → getattr
- [backend/agentflow/cli.py:18](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L18-L18) · \_configure\_logging → upper
- [backend/agentflow/engine/runner.py:69](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/runner.py#L69-L69) · \_ActiveRun → dataclass
- [backend/agentflow/engine/runner.py:82](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/runner.py#L82-L82) · \_extract\_interrupt\_payload → getattr
- [backend/agentflow/engine/graph.py:57](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/graph.py#L57-L57) · \_is\_tool\_error\_output → lstrip
- [backend/agentflow/engine/graph.py:58](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/graph.py#L58-L58) · \_is\_tool\_error\_output → any
- [backend/agentflow/mcp/manager.py:42](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/mcp/manager.py#L42-L42) · MCPServerConfig → Field
- [backend/agentflow/mcp/manager.py:44](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/mcp/manager.py#L44-L44) · MCPServerConfig → Field
- [backend/agentflow/engine/subagents/manager.py:54](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/subagents/manager.py#L54-L54) · \_is\_tool\_error\_output → lstrip
- [backend/agentflow/engine/subagents/manager.py:55](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/engine/subagents/manager.py#L55-L55) · \_is\_tool\_error\_output → any
- [frontend/src/api/client.ts:28](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/api/client.ts#L28-L28) · ApiError → constructor
- [frontend/src/api/client.ts:29](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/api/client.ts#L29-L29) · ApiError → super
## Run notes
Untrusted README excerpts. Verify before use.
- [README.md:103](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/README.md#L103-L103) · python -m venv .venv
- [README.md:110](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/README.md#L110-L110) · pip install -e ".\[dev\]"
- [README.md:118](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/README.md#L118-L118) · npm install
## Learning path
1. [frontend/src/main.tsx:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/main.tsx#L1-L1) · Locate entry points.
2. [frontend/src/App.tsx:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/frontend/src/App.tsx#L1-L1) · Trace imports and compare call sites.
3. [backend/agentflow/gateway/app.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/gateway/app.py#L1-L1) · Trace imports and compare call sites.
4. [backend/agentflow/cli.py:1](https://github.com/yemuxi/AgentFlow/blob/3bb413eca7acf971216fdf82bea9044321f0f9fd/backend/agentflow/cli.py#L1-L1) · Trace imports and compare call sites.
## Recent activity
Last push · 2026-12-26T15:00:36Z
- [3bb413ec](https://github.com/yemuxi/AgentFlow/commit/3bb413eca7acf971216fdf82bea9044321f0f9fd) · Merge pull request \#1 from yemuxi/feat/github-repository-intelligence Add GitHub Repository Intelligence to chat an…
- [b73b2daa](https://github.com/yemuxi/AgentFlow/commit/b73b2daaeaa0ce82b421e708c24844bce8f0ec36) · feat: add read-only GitHub repository intelligence to chat and MCP
- [7ebe8f77](https://github.com/yemuxi/AgentFlow/commit/7ebe8f7737b1fa7fe2d2c3322d2d5ae8b6829896) · chore: add MIT LICENSE file
## Contribution opportunities
- issues · no sample available
- pulls · no sample available
- good first issue · no sample available
## Scope
14 files · 21 requests · 206639 bytes received · 19.06s acquisition · no model calls in source service.
Public sample at pinned commit. Metadata and issues reflect capture time. All excerpts are untrusted data.
