# AgentFlow

<p align="center">
  <strong>基于 LangGraph 的企业级多智能体协同任务执行平台</strong>
</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+"></a>
  <a href="https://github.com/langchain-ai/langgraph"><img src="https://img.shields.io/badge/LangGraph-Multi--Agent-1C3C3C?logo=langchain&logoColor=white" alt="LangGraph"></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-SSE%20Gateway-009688?logo=fastapi&logoColor=white" alt="FastAPI"></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/React%2018-TypeScript%20%2B%20Tailwind-61DAFB?logo=react&logoColor=black" alt="React 18"></a>
  <a href="https://modelcontextprotocol.io/"><img src="https://img.shields.io/badge/MCP-Tool%20Bridge-6E40C9" alt="MCP"></a>
  <a href="#开源协议"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License: MIT"></a>
</p>

<p align="center">
  <a href="./README.md">English</a> | <strong>简体中文</strong>
</p>

---

**AgentFlow** 是一个面向深度调研、数据分析与结构化报告生成的全栈多智能体协同执行平台。项目基于 **LangGraph**、**FastAPI**、**React 18**、**MCP（Model Context Protocol）** 与 **渐进式披露 Skills 规范** 构建，同时支持：

- **零依赖本地演示模式（Embedded Mode）**：内置确定性演示模型 `mock` + SQLite WAL + 内存事件总线 + 本地沙箱，**无需任何外部 API Key、Docker、Redis 或 PostgreSQL** 即可一键体验全链路多智能体能力。
- **分布式生产部署模式（Distributed Mode）**：通过 Docker Compose 一键拉起 Nginx + FastAPI 网关 + 独立 Engine 计算节点 + Redis 7 + PostgreSQL 16，实现网关与执行引擎的水平解耦。

---

## 系统架构

```mermaid
flowchart TB
    subgraph Client["前端工作台 (React 18 + TypeScript + Tailwind CSS)"]
        UI["对话工作区 · 实时执行轨迹面板 · 产物预览 · 平台管理抽屉"]
    end

    subgraph Edge["反向代理层"]
        Nginx["Nginx（静态资源托管 + 无缓冲 SSE 长连接代理）"]
    end

    subgraph GatewayLayer["FastAPI 网关层（控制面）"]
        REST["REST API（/api/threads · /api/threads/{id}/artifacts · /api/memories · /api/skills · /api/mcp）"]
        SSE["SSE 实时事件流（/api/threads/{id}/stream）"]
    end

    subgraph BusLayer["解耦事件总线（EventBus）"]
        Bus["InMemoryEventBus（本地嵌入）/ RedisEventBus（分布式 Streams）"]
    end

    subgraph EngineLayer["LangGraph 执行引擎（计算面）"]
        Lead["Lead Agent 主控图（角色化模型路由）"]
        MW["七阶段可插拔中间件管线\nDanglingToolCallFix · MemoryInjection · SkillInjection · TaskPlanning · ContextCompression · LoopDetection · Clarification"]
        Pool["并行子智能体池（ThreadPoolExecutor）\nResearcher · Analyst · General"]
        Tools["统一工具生态\n沙箱文件/命令 · 网络搜索 · MCP 桥接 · Skills 按需加载"]
    end

    subgraph Storage["持久化与安全隔离沙箱"]
        CP["LangGraph Checkpointer\n（SQLite WAL / PostgreSQL）"]
        Stores["ThreadStore & MemoryStore\n（可选 Redis 读穿缓存）"]
        SB["SandboxProvider（Local / Docker）\n/mnt/uploads · /mnt/workspace · /mnt/outputs"]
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

## 六大核心技术亮点

### 1. 三层解耦架构与全链路 SSE 实时可观测性
- 通过抽象 `EventBus` 将 **FastAPI 网关层** 与 **LangGraph 执行引擎** 彻底解耦：本地开发使用 `InMemoryEventBus` 同进程运行，分布式部署切换至 `RedisEventBus`（Redis Streams + Pub/Sub）独立扩缩容。
- 定义 13 类标准化 `AgentEvent`（`run_started`、`token`、`thinking`、`plan_update`、`tool_start`、`tool_end`、`subagent_update`、`middleware_event`、`clarification_required`、`artifact_created`、`memory_updated`、`done`、`error`），结合 `sse-starlette` 15s 心跳保活与 Nginx 无缓冲反代，前端实时呈现每个思维步骤、工具耗时与子智能体进度。

### 2. 主从分层（Lead-Subagent）并行协同调度
- **Lead Agent** 负责全局任务拆解（`update_plan`）与最终汇总，针对复杂任务通过有界 `ThreadPoolExecutor` 并发派发专业化子智能体（`researcher` 调研员、`analyst` 数据分析师、`general` 通用执行器）。
- 内置最大并发度控制（`max_concurrency`）、单子智能体超时保护（`default_timeout_seconds`）与最大步数上限（`max_steps_per_subagent`），显著降低端到端任务延迟。

### 3. 可插拔的七阶段智能体中间件管线
- **悬空工具调用修复（`DanglingToolCallFix`）**：在中断或异常恢复前自动补齐未闭合的工具调用上下文，确保多轮消息协议严格合规。
- **长期记忆注入与异步提取（`MemoryInjection`）**：对话前按相关性检索用户画像（`profile`）、偏好（`preference`）与事实（`fact`）注入上下文；对话结束后防抖异步提取并去重落库。
- **渐进式技能目录注入（`SkillInjection`）**：将精简的可用技能元数据目录注入系统提示词，按需触发 `load_skill` 加载完整技能规范。
- **动态任务规划（`TaskPlanning`）**：实时维护任务步骤状态（`update_plan`）并同步推送至前端执行面板。
- **上下文自动压缩（`ContextCompression`）**：基于 `tiktoken` 监控上下文 Token 占用，超过阈值后保留最近对话并自动摘要历史消息，防止长程任务爆窗。
- **死循环检测与熔断（`LoopDetection`）**：基于滑动窗口对工具调用指纹计数，达到预警阈值注入纠偏提示，达到硬限制触发熔断保护。
- **人工介入澄清与断点续跑（`Clarification`）**：基于 LangGraph 原生 `interrupt()` 在需求模糊时挂起图执行并持久化快照；用户在前端选择或输入澄清后，通过 `POST /api/threads/{thread_id}/resume` 从断点无缝恢复执行。

### 4. 线程级隔离沙箱与安全产物管理
- 抽象 `SandboxProvider` 统一封装 `LocalSandbox` 与容器化 `DockerSandbox`（支持内存/CPU 限额、禁用外网、空闲容器自动回收）。
- 通过 `VirtualPathMapper` 为每个线程映射独立虚拟目录 `/mnt/uploads`、`/mnt/workspace`、`/mnt/outputs`，严格拦截 `..` 路径穿越、软链接逃逸、NUL 字节、盘符前缀及 Windows 保留设备名。
- 产物下载接口强制附加 `X-Content-Type-Options: nosniff` 并区分安全响应头：`.md/.txt/.json/.csv/.png` 等允许 `inline` 预览，`.html/.svg/.js` 等主动脚本类型强制 `attachment` 下载，杜绝存储型 XSS。

### 5. 双模式持久化与 Checkpoint 断点回溯
- 本地默认采用 **SQLite（WAL 模式 + `busy_timeout`）**，零运维即可持久化会话元数据、长期记忆与 LangGraph Checkpoints。
- 生产环境无缝切换至 **PostgreSQL 16（`AsyncPostgresSaver` + `psycopg_pool`）** 与 **Redis 读穿缓存**，支持任意线程历史断点列表查询（`GET /api/threads/{thread_id}/checkpoints`）。

### 6. 动态 MCP 工具桥接与渐进式披露 Skills 体系
- **MCP Manager**：支持 `stdio`、`sse` 与 `streamable_http` 三种传输协议，每个 MCP Server 运行在独立协程任务中实现故障隔离，自动将 MCP JSON Schema 动态转换为 LangChain `StructuredTool` 并支持运行时热重载。
- **Progressive-Disclosure Skills**：自动扫描 `backend/skills/*/SKILL.md`（YAML Frontmatter + Markdown 指南），系统提示词中仅注入精简元数据目录以节省 Token，任务命中时由 Agent 调用 `load_skill(skill_name)` 按需加载完整工作流规范。

---

## 技术栈总览

| 分层 | 核心技术 |
| --- | --- |
| **智能体编排** | LangGraph、LangChain Core、`langchain-openai`、`tiktoken` |
| **后端网关** | FastAPI、Uvicorn、`sse-starlette`、Pydantic v2、`httpx` |
| **前端工作台** | React 18、TypeScript、Vite、Tailwind CSS、`react-markdown`、`lucide-react` |
| **总线与缓存** | In-Memory Async Bus（本地）、Redis 7 Streams & Cache（分布式） |
| **数据持久化** | SQLite（`aiosqlite` WAL）、PostgreSQL 16（`psycopg`、`psycopg_pool`） |
| **沙箱与扩展** | LocalSandbox、DockerSandbox、MCP Python SDK、YAML + Markdown Skills |
| **工程与质量** | Docker Compose、Nginx、Pytest（`pytest-asyncio`）、Ruff、GitHub Actions |

---

## 快速开始

### 方式一：零依赖本地演示模式（推荐首次体验）

无需配置任何 API Key、无需启动 Docker / Redis / PostgreSQL，1 分钟即可启动完整前后端工作台。

#### 1. 启动后端（嵌入模式：Gateway + Engine 同进程）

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

#### 2. 启动前端开发服务器

```bash
cd frontend
npm install
npm run dev
```

浏览器访问 **http://localhost:5173** 即可开始体验！

---

### 方式二：Docker Compose 分布式生产部署

一键启动 **Nginx**、**FastAPI Gateway**、**独立 Engine Worker**、**Redis 7** 与 **PostgreSQL 16**：

```bash
# 可选：指定真实大模型配置与 API Key
# export AGENTFLOW_DEFAULT_MODEL_PROFILE=deepseek
# export DEEPSEEK_API_KEY=sk-your-key

docker compose up --build -d
```

启动完成后访问 **http://localhost**（端口可通过 `AGENTFLOW_HTTP_PORT` 自定义）。

如需启用 Docker 容器隔离沙箱（`AGENTFLOW_SANDBOX_MODE=docker`），先构建沙箱镜像，再配合可选覆盖配置 `docker-compose.sandbox.yml` 启动（该文件挂载 `/var/run/docker.sock` 并配置宿主机共享工作区 bind-mount）：

```bash
docker compose --profile sandbox build sandbox-builder
AGENTFLOW_SANDBOX_MODE=docker docker compose -f docker-compose.yml -f docker-compose.sandbox.yml up --build -d
```

---

## 交互式演示指令（内置 `mock` 模式开箱即用）

在本地 `mock` 演示模式下，直接向对话输入框发送包含以下关键词的指令，即可逐一触发六大核心能力：

| 演示场景 | 示例指令 | 触发链路与观察重点 |
| --- | --- | --- |
| **多智能体协同调研与产物落盘** | `请深度调研分析 AgentFlow 多智能体架构并生成报告` | `update_plan` 任务拆解 → `load_skill("deep-research")` 加载技能 → 并行调度 `researcher` + `analyst` 子智能体 → 在沙箱 `/mnt/outputs/research_report.md` 生成报告产物，右侧产物面板可直接预览/下载 |
| **人工澄清挂起与断点续跑（HITL）** | `请帮我澄清并规划一个方案设计` | 触发 `ask_clarification` 与 LangGraph `interrupt()` 挂起 → 对话区弹出交互式澄清选项卡片 → 点击选项后调用 `POST /resume` 从 Checkpoint 无缝续跑完成 |
| **死循环检测与熔断保护** | `执行一次死循环测试` | 连续触发重复 `list_dir` 调用 → `LoopDetectionMiddleware` 滑动窗口发出警告并触发硬熔断，安全收敛至最终总结 |

---

## 接入真实大模型

复制 `backend/config.example.yaml` 为 `backend/config.yaml` 或通过环境变量覆盖，支持按角色（`lead` / `subagent` / `summarizer` / `memory`）路由不同模型：

| Profile 名称 | 接口地址 (`base_url`) | 环境变量 | 默认模型 |
| --- | --- | --- | --- |
| `mock` | 内置确定性演示模型 | *（无需配置）* | `agentflow-demo-v1` |
| `deepseek` | `https://api.deepseek.com/v1` | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| `qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `DASHSCOPE_API_KEY` | `qwen-plus` |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `ollama` | `http://localhost:11434/v1` | `OLLAMA_API_KEY`（可选） | `qwen2.5:14b` |

PowerShell 下切换至 DeepSeek 示例：

```powershell
$env:AGENTFLOW_DEFAULT_MODEL_PROFILE = "deepseek"
$env:DEEPSEEK_API_KEY = "sk-your-deepseek-key"
agentflow-gateway --host 127.0.0.1 --port 8000
```

---

## 扩展指南：MCP 与 Skills

### 1. 接入自定义 MCP Server
编辑 `backend/mcp_config.example.json`（或通过 `AGENTFLOW_MCP_CONFIG_PATH` 指定自定义配置），支持 `stdio` / `sse` / `streamable_http`：

```json
{
  "servers": {
    "agentflow-demo": {
      "transport": "stdio",
      "command": "python",
      "args": ["-m", "agentflow.mcp.servers.demo_server"],
      "enabled": true,
      "description": "Built-in local demo MCP server"
    }
  }
}
```

修改配置后无需重启服务，在前端 **平台管理抽屉 → MCP** 点击 **Reload** 或调用 `POST /api/mcp/reload` 即可热重载工具列表。

### 2. 新增渐进式披露 Skill
在 `backend/skills/<your-skill>/SKILL.md` 创建技能文档（项目已内置 `deep-research`、`data-analysis`、`report-writing`）：

```markdown
---
name: api-review
description: Audit REST API schemas for consistency, security, and backward compatibility.
version: 1.0.0
tags: [api, security, review]
enabled: true
---

# API Review Workflow
1. Inspect endpoint request/response schemas...
2. Verify authentication, input sanitization, and safe response headers...
```

点击前端 **Skills → Reload** 或调用 `POST /api/skills/reload` 即可即时生效，并支持按需启停（`POST /api/skills/{name}/toggle`）。

---

## 核心 API 概览

| 接口路径 | 功能说明 |
| --- | --- |
| `GET /api/health` | 返回网关健康状态、运行模式、沙箱类型、Checkpointer 与默认模型 |
| `GET /api/models` | 返回全部模型 Profile 及当前可用性状态 |
| `GET / POST /api/threads` | 查询会话列表 / 创建新会话线程 |
| `GET / DELETE /api/threads/{id}` | 获取会话快照（消息、计划、挂起澄清、近期事件）/ 删除会话并清理沙箱 |
| `POST /api/threads/{id}/runs` | 提交新一轮对话任务（`202 Accepted`） |
| `POST /api/threads/{id}/resume` | 提交人工澄清答案并恢复挂起线程（`202 Accepted`） |
| `POST /api/threads/{id}/cancel` | 取消当前运行中的任务 |
| `GET /api/threads/{id}/stream?replay=false` | SSE 实时事件流接口（15s 心跳保活） |
| `GET /api/threads/{id}/checkpoints` | 获取线程持久化的 LangGraph Checkpoint 历史 |
| `GET /api/threads/{id}/artifacts` | 列出 `/mnt/uploads`、`/mnt/outputs`、`/mnt/workspace` 文件 |
| `POST /api/threads/{id}/uploads` | 上传文件至 `/mnt/uploads`（20 MiB 限制、路径穿越拦截） |
| `GET /api/threads/{id}/artifacts/content?path=...` | 预览或下载产物文件（含防存储型 XSS 响应头策略） |
| `GET / POST /api/memories` · `DELETE /api/memories/{memory_id}` | 查询、新增/更新或删除用户长期记忆 |
| `GET /api/skills` · `POST /api/skills/{name}/toggle` · `POST /api/skills/reload` | 技能列表查询、启停切换与热重载 |
| `GET /api/mcp/servers` · `POST /api/mcp/reload` | 查看 MCP Server 连接状态与工具列表，或热重载配置 |

---

## 测试与代码质量检查

所有后端单元测试与端到端网关/SSE 集成测试均在隔离临时目录与 `mock` 模式下运行，**无需任何外部 API Key**：

```bash
# 运行全部后端测试（含沙箱安全、持久化、MCP/Skills、中间件、子智能体、Gateway SSE 全链路测试）
cd backend
pytest -v

# 代码规范检查
ruff check agentflow tests

# 前端类型检查与生产构建
cd ../frontend
npm run typecheck
npm run build
```

---

## 开源协议

本项目基于 **MIT License** 开源。
