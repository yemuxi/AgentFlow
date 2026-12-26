# AgentFlow

**基于 LangGraph 的自适应多智能体协作与代码仓库深度分析平台**

[![CI](https://github.com/yemuxi/AgentFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/yemuxi/AgentFlow/actions/workflows/ci.yml)
[![MIT](https://img.shields.io/badge/license-MIT-15836b)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.11%2B-3572a5)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178c6)
![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-146754)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ed)

[简体中文](README.md) · [English](README_zh.md) · **[交互演示](https://yemuxi.github.io/AgentFlow/)** · [本地展示文件](docs/index.html) · [评测报告](evals/reports/mock/report.md)

输入 `/deep yemuxi/AgentFlow`，查看入口文件、依赖和调用位置，点击引用就能回到固定提交的源码。继续在知识库中追问，或切换到运行监控，查看哪些步骤并行、哪些工具失败、哪些结果经过纠错。

[![AgentFlow · Offline replay](docs/images/showcase.png)](https://yemuxi.github.io/AgentFlow/)

> 静态演示回放一次使用 Mock 模型和真实 Git 对象的执行。页面无需密钥，支持中英文切换、逐步播放和查看原始指标。

## 从提问到证据

![AgentFlow workspace](docs/images/workspace.png)

图中是 AgentFlow 自身的[仓库分析报告](docs/showcase/report.md)。样本来自提交 `3bb413e`，覆盖 14 个文件。结构与证据两个角色读取同一份采样结果。Mock 只演示调度，源码位置由静态解析器生成。

| 能力 | 实现与边界 |
|---|---|
| [评测](evals/README.md) | 150 道测试任务、5 道开发任务、4 种策略。按配置指纹恢复，导出 JSON、CSV、Markdown 和 SVG。 |
| [自适应路由](backend/agentflow/engine/routing.py) | 根据显式命令、目标、依赖和预算选择直接工具、单智能体、多智能体或澄清。 |
| [GitHub](backend/agentflow/github/) | 公开仓库只读采样。Python AST 与 JS/TS 词法分析。导出 HTML 或 Markdown，按提交复用索引。 |
| [RAG](backend/agentflow/rag/) | 按标题、函数与行分块，融合 BM25 与本地 LSA。支持 PDF、DOCX、Markdown、TXT、CSV、JSON 和源码。 |
| [核验](backend/agentflow/engine/verification.py) | 检查格式、数值、工具状态、文件与引用行号。修正路径和 JSON 围栏，限制只读重试。 |
| [运行监控](backend/agentflow/observability/) | 保留 30 天脱敏记录，按模型、任务、角色、状态与策略过滤。显示耗时、用量和估算成本。 |

## 快速开始

完整克隆仓库，使用 Python 3.11+、Node.js 22 和 Git。在仓库根目录执行。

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

打开 [本地工作区](http://127.0.0.1:5173)。依赖安装后可离线体验以下流程。

1. 点击 **Deep analysis**，按 Enter。离线模式只对 `yemuxi/AgentFlow` 使用固定版本。用 `python demo.py` 启动联网模式，再试 `/github pallets/flask` 或 `/deep pallets/flask`。
2. 打开 **Knowledge base**，选仓库或创建集合并上传文件。搜索 `EngineRuntime`，点击 **Preview** 查看证据，或 **Ask in chat** 发送 `/kb <base_id> <query>`。
3. 试试 `/calc (58+22)/4`、`/ls` 或“并行调研并生成报告”。进入 **Run monitor** 选择一条记录，展开工具节点并导出 CSV。

<details><summary>查看知识库和运行监控截图</summary>

![Knowledge](docs/images/knowledge.png)
![Trace viewer](docs/images/monitor.png)

</details>

## 实测结果

![MOCK benchmark](evals/reports/mock/comparison.svg)

2026-12-26 UTC，Windows，Python 3.11.5，`agentflow-demo-v1`。同一批 150 道任务分别执行一次。任务通过要求答案、指定工具及适用的协作或引用条件同时满足。

| 策略 | 通过 | 工具集合完全匹配 | 平均毫秒 | P95 ms | 平均工具调用 |
|---|---:|---:|---:|---:|---:|
| single | 56/150 | 42.7% | 70.3 | 134.9 | 1.27 |
| fixed | 62/150 | 22.7% | 92.9 | 162.2 | 2.62 |
| adaptive | 62/150 | 42.7% | 79.1 | 174.8 | 1.67 |
| verified | 70/150 | 42.7% | 79.1 | 172.1 | 1.71 |

自适应与固定协作通过数相同，平均工具调用更少，P95 更高。纠错修复 8 项，没有新增失败。单智能体无法满足强制双人协作要求。前三组仅按答案评分均为 41.3%。Mock 的 12 道自然语言源码引用题全部失败。Token 与成本未知，真实模型效果待测。

[独立检索评测](evals/retrieval/results.json)使用 269 个代码与文档块、20 个标注查询。Recall@5 依次为 BM25 85%、LSA 85%、RRF 90%、加覆盖率重排 85%。差异只有 1 道题，默认关闭重排。

## 架构与部署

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

前端位于 `frontend/src`，引擎、网关与工具位于 `backend/agentflow`。演示启动器固定使用 Mock。常规服务使用[配置示例](backend/config.example.yaml)与环境变量，支持 OpenAI 兼容接口、MCP、Skills、长期记忆及断点续跑。用 `docker compose up --build` 启动完整开发栈。详见[架构说明](docs/architecture.md)与[分布式验证](docs/distributed.md)。

## 测试与复现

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

详见[评测协议](evals/README.md)。检索只覆盖采样文件，JS/TS 调用关系是静态推断。匿名请求受 GitHub 限流。核验无法保证开放问题的事实正确性。用户标识只用于数据分区，部署前需加入认证和隔离。下一步将扩大跨仓库标注集、验证真实模型成本并支持更完整的语法解析。

[MIT](LICENSE)
