"""Generate publication-grade System Architecture Diagrams (EN & ZH) for AgentFlow using Matplotlib."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

DOCS_DIR = Path(__file__).resolve().parent


def _add_shadow_box(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    facecolor: str,
    edgecolor: str,
    linewidth: float = 1.6,
    radius: float = 1.1,
    alpha: float = 1.0,
    zorder: int = 2,
    shadow: bool = True,
    linestyle: str = "-",
) -> FancyBboxPatch:
    if shadow:
        sh = FancyBboxPatch(
            (x + 0.35, y - 0.35),
            w,
            h,
            boxstyle=f"round,pad=0,rounding_size={radius}",
            facecolor="#020617",
            edgecolor="none",
            alpha=0.35,
            zorder=zorder - 1,
        )
        ax.add_patch(sh)

    box = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=linewidth,
        linestyle=linestyle,
        alpha=alpha,
        zorder=zorder,
    )
    ax.add_patch(box)
    return box


def _add_arrow(
    ax: plt.Axes,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    color: str = "#94A3B8",
    style: str = "-|>",
    lw: float = 1.8,
    rad: float = 0.0,
    zorder: int = 6,
) -> None:
    arr = FancyArrowPatch(
        start,
        end,
        arrowstyle=style,
        mutation_scale=13,
        linewidth=lw,
        color=color,
        connectionstyle=f"arc3,rad={rad}",
        zorder=zorder,
    )
    ax.add_patch(arr)


def _add_tag(
    ax: plt.Axes,
    x: float,
    y: float,
    text: str,
    *,
    bg: str,
    fg: str,
    edge: str,
    fontsize: float = 7.8,
    pad: float = 0.32,
    ha: str = "center",
    zorder: int = 8,
) -> None:
    ax.text(
        x,
        y,
        text,
        ha=ha,
        va="center",
        fontsize=fontsize,
        fontweight="bold",
        color=fg,
        zorder=zorder,
        bbox={
            "boxstyle": f"round,pad={pad},rounding_size=0.4",
            "facecolor": bg,
            "edgecolor": edge,
            "linewidth": 1.0,
        },
    )


def render_architecture(lang: str, out_path: Path) -> None:
    zh = lang == "zh"

    plt.rcParams["font.sans-serif"] = (
        ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        if zh
        else ["Segoe UI", "DejaVu Sans", "Arial"]
    )
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(18, 11.4), dpi=220)
    fig.patch.set_facecolor("#0B1120")
    ax.set_facecolor("#0B1120")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 65)
    ax.axis("off")

    # Subtle dot grid background for an architectural blueprint aesthetic
    gx = [i for i in range(2, 100, 3)]
    gy = [j for j in range(2, 64, 3)]
    ax.scatter(
        [x for x in gx for _ in gy],
        [y for _ in gx for y in gy],
        s=2.0,
        color="#1E293B",
        alpha=0.55,
        zorder=0,
    )

    # ── Header ───────────────────────────────────────────────────────────────
    title = (
        "AgentFlow 多智能体任务协同与自主执行平台 · 系统架构图"
        if zh
        else "AgentFlow — Multi-Agent Collaborative Execution Platform Architecture"
    )
    subtitle = (
        "LangGraph 状态图引擎  ·  FastAPI / SSE 解耦网关  ·  7 阶段 Middleware 责任链  ·  主从并行 Subagents  ·  隔离沙箱 / MCP / Skills / 长期记忆"
        if zh
        else "Decoupled FastAPI + SSE Gateway  ·  LangGraph StateGraph  ·  7-Stage Middleware Chain  ·  Parallel Subagents  ·  Sandbox / MCP / Skills / Long-Term Memory"
    )
    ax.text(
        50,
        62.1,
        title,
        ha="center",
        va="center",
        fontsize=17.5,
        fontweight="bold",
        color="#F8FAFC",
        zorder=5,
    )
    ax.text(
        50,
        59.4,
        subtitle,
        ha="center",
        va="center",
        fontsize=9.3,
        color="#94A3B8",
        zorder=5,
    )

    # ── Layer 1: Client & Edge ───────────────────────────────────────────────
    _add_tag(
        ax,
        3.0,
        56.6,
        "LAYER 1 · 交互与接入层" if zh else "LAYER 1 · CLIENT & EDGE",
        bg="#172554",
        fg="#93C5FD",
        edge="#2563EB",
        ha="left",
        fontsize=7.6,
    )

    # Frontend card
    _add_shadow_box(
        ax, 3.0, 48.2, 42.5, 7.2, facecolor="#111C35", edgecolor="#3B82F6", linewidth=1.7
    )
    ax.text(
        5.0,
        53.6,
        "Web Studio 前端工作台" if zh else "Web Studio Frontend",
        fontsize=11.2,
        fontweight="bold",
        color="#EFF6FF",
        va="center",
        zorder=4,
    )
    _add_tag(
        ax, 43.8, 53.6, "React 18 · Vite · TS · Tailwind", bg="#1E3A8A", fg="#BFDBFE", edge="#3B82F6", ha="right", fontsize=7.3
    )
    ax.text(
        5.0,
        50.4,
        (
            "• SSE 流式 Markdown 对话 · 人工澄清交互卡片 (ClarificationCard)\n"
            "• 实时执行面板（任务规划 / 并行 Subagent 卡片 / 中间件日志 / 沙箱产物 / Checkpoints）"
            if zh
            else "• Live SSE Markdown Chat · Interactive Human-in-the-Loop Clarification Card\n"
            "• Runtime Inspector (Plan · Parallel Subagent Cards · Middleware Logs · Artifacts · Checkpoints)"
        ),
        fontsize=8.1,
        color="#CBD5E1",
        va="center",
        linespacing=1.55,
        zorder=4,
    )

    # Nginx card
    _add_shadow_box(
        ax, 54.5, 48.2, 42.5, 7.2, facecolor="#111C35", edgecolor="#06B6D4", linewidth=1.7
    )
    ax.text(
        56.5,
        53.6,
        "Nginx 反向代理与流量网关" if zh else "Nginx Reverse Proxy",
        fontsize=11.2,
        fontweight="bold",
        color="#ECFEFF",
        va="center",
        zorder=4,
    )
    _add_tag(
        ax, 95.3, 53.6, "Port 80 · SSE No-Buffering", bg="#164E63", fg="#A5F3FC", edge="#06B6D4", ha="right", fontsize=7.3
    )
    ax.text(
        56.5,
        50.4,
        (
            "• 托管前端 SPA 静态资源与 /api/* HTTP/1.1 Keepalive 反向代理\n"
            "• 针对 /api/threads/*/stream 显式关闭 proxy_buffering & gzip，保障毫秒级 SSE 推流"
            if zh
            else "• Serves Frontend SPA static bundle & proxies /api/* over HTTP/1.1 keepalive\n"
            "• Disables proxy_buffering & gzip on /api/threads/*/stream for zero-lag SSE streaming"
        ),
        fontsize=8.1,
        color="#CBD5E1",
        va="center",
        linespacing=1.55,
        zorder=4,
    )

    # Arrow Frontend <-> Nginx
    _add_arrow(ax, (45.7, 51.8), (54.3, 51.8), color="#38BDF8", style="<|-|>", lw=2.0)
    ax.text(50.0, 53.0, "HTTP / SSE", ha="center", va="center", fontsize=7.8, fontweight="bold", color="#7DD3FC", zorder=7)

    # ── Layer 2: Gateway & Event Bus ─────────────────────────────────────────
    _add_tag(
        ax,
        3.0,
        45.6,
        "LAYER 2 · 服务网关与解耦事件总线" if zh else "LAYER 2 · DECOUPLED GATEWAY & EVENT BUS",
        bg="#1E1B4B",
        fg="#C4B5FD",
        edge="#7C3AED",
        ha="left",
        fontsize=7.6,
    )

    # FastAPI Gateway
    _add_shadow_box(
        ax, 3.0, 37.2, 42.5, 7.2, facecolor="#14162E", edgecolor="#8B5CF6", linewidth=1.7
    )
    ax.text(
        5.0,
        42.6,
        "FastAPI 网关服务 (Gateway)" if zh else "FastAPI Gateway Service",
        fontsize=11.2,
        fontweight="bold",
        color="#F5F3FF",
        va="center",
        zorder=4,
    )
    _add_tag(
        ax, 43.8, 42.6, "Port 8000 · sse-starlette", bg="#3B0764", fg="#DDD6FE", edge="#8B5CF6", ha="right", fontsize=7.3
    )
    ax.text(
        5.0,
        39.4,
        (
            "• 会话与运行控制：/threads · /runs · /resume · /cancel · /checkpoints · /stream\n"
            "• 平台与产物管理：/artifacts (流式下载+防XSS) · /uploads · /memories · /skills · /mcp"
            if zh
            else "• Session & Run Control: /threads · /runs · /resume · /cancel · /checkpoints · /stream\n"
            "• Platform & Artifacts: /artifacts (streamed + XSS-safe) · /uploads · /memories · /skills · /mcp"
        ),
        fontsize=8.1,
        color="#CBD5E1",
        va="center",
        linespacing=1.55,
        zorder=4,
    )

    # Dual-Mode Event Bus
    _add_shadow_box(
        ax, 54.5, 37.2, 42.5, 7.2, facecolor="#1C1428", edgecolor="#EC4899", linewidth=1.7
    )
    ax.text(
        56.5,
        42.6,
        "双模式解耦事件总线 (EventBus)" if zh else "Dual-Mode Decoupled EventBus",
        fontsize=11.2,
        fontweight="bold",
        color="#FDF2F8",
        va="center",
        zorder=4,
    )
    _add_tag(
        ax, 95.3, 42.6, "Redis Streams+Pub/Sub | InMemory", bg="#500724", fg="#FBCFE8", edge="#EC4899", ha="right", fontsize=7.2
    )
    ax.text(
        56.5,
        39.4,
        (
            "• 分布式模式：Redis Streams 派发指令 + Pub/Sub 实时推流 + 历史事件重放\n"
            "• 本地开发模式：自动降级为 InMemoryEventBus，零外部依赖一键启动调试"
            if zh
            else "• Distributed Mode: Redis Streams command queue + Pub/Sub SSE push + replay history\n"
            "• Embedded Mode: Auto-fallback to InMemoryEventBus for zero-dependency local dev"
        ),
        fontsize=8.1,
        color="#CBD5E1",
        va="center",
        linespacing=1.55,
        zorder=4,
    )

    # Clean orthogonal elbow connector from Nginx down to FastAPI Gateway
    elbow_x = [68.0, 68.0, 24.25, 24.25]
    elbow_y = [48.1, 46.3, 46.3, 44.7]
    ax.plot(elbow_x[:3], elbow_y[:3], color="#A78BFA", linewidth=1.8, zorder=6)
    _add_arrow(ax, (24.25, 46.3), (24.25, 44.5), color="#A78BFA", style="-|>", lw=1.8)
    ax.text(
        46.0,
        46.9,
        "Reverse Proxy (/api/*)" if not zh else "反向代理 (/api/*)",
        ha="center",
        va="center",
        fontsize=7.3,
        fontweight="bold",
        color="#C4B5FD",
        zorder=7,
    )

    _add_arrow(ax, (45.7, 40.8), (54.3, 40.8), color="#F472B6", style="<|-|>", lw=2.0)
    ax.text(
        50.0,
        42.3,
        "Commands /\n13 SSE Events",
        ha="center",
        va="center",
        fontsize=7.3,
        fontweight="bold",
        color="#F9A8D4",
        zorder=7,
    )

    # ── Layer 3: LangGraph Agent Execution Engine ────────────────────────────
    _add_tag(
        ax,
        3.0,
        34.6,
        "LAYER 3 · LANGGRAPH 智能体核心执行引擎 (ENGINE WORKER)" if zh else "LAYER 3 · LANGGRAPH AGENT EXECUTION ENGINE",
        bg="#052E16",
        fg="#86EFAC",
        edge="#10B981",
        ha="left",
        fontsize=7.6,
    )

    # Outer hero box for Engine
    _add_shadow_box(
        ax, 3.0, 14.5, 94.0, 18.8, facecolor="#0D192B", edgecolor="#10B981", linewidth=1.8, radius=1.3
    )

    # Arrow Bus <-> Engine
    _add_arrow(ax, (75.8, 37.0), (75.8, 33.5), color="#34D399", style="<|-|>", lw=2.1)
    ax.text(
        77.0,
        35.3,
        "START / RESUME / CANCEL  |  Live AgentEvents" if not zh else "任务指令消费  |  实时事件回传",
        ha="left",
        va="center",
        fontsize=7.6,
        fontweight="bold",
        color="#6EE7B7",
        zorder=7,
    )

    # 3A: 7-Stage Middleware Chain (Left)
    _add_shadow_box(
        ax, 4.8, 16.0, 29.2, 15.8, facecolor="#111F36", edgecolor="#F59E0B", linewidth=1.4, shadow=False
    )
    ax.text(
        19.4,
        30.5,
        "7 阶段可插拔 Middleware 责任链" if zh else "7-Stage Pluggable Middleware Chain",
        ha="center",
        va="center",
        fontsize=9.5,
        fontweight="bold",
        color="#FEF3C7",
        zorder=5,
    )
    mw_items = (
        [
            ("P10", "DanglingToolCallFix · 孤立工具调用自愈"),
            ("P20", "MemoryInjection · 长期记忆注入与提取"),
            ("P30", "SkillInjection · Skills 渐进目录注入"),
            ("P40", "TaskPlanning · 任务规划状态同步"),
            ("P50", "ContextCompression · Token 水印自动压缩"),
            ("P60", "LoopDetection · 滑动窗口死循环熔断"),
            ("P70", "Clarification · LangGraph interrupt() 澄清"),
        ]
        if zh
        else [
            ("P10", "DanglingToolCallFix · Repair orphan calls"),
            ("P20", "MemoryInjection · Profile/Prefs + Extract"),
            ("P30", "SkillInjection · Progressive catalog"),
            ("P40", "TaskPlanning · Structured plan & SSE"),
            ("P50", "ContextCompression · tiktoken + watermark"),
            ("P60", "LoopDetection · SHA-256 window + breaker"),
            ("P70", "Clarification · Single-owner interrupt()"),
        ]
    )
    for idx, (prio, label) in enumerate(mw_items):
        yy = 28.4 - idx * 1.85
        _add_shadow_box(
            ax, 6.0, yy - 0.65, 26.8, 1.45, facecolor="#1E293B", edgecolor="#475569", linewidth=0.9, radius=0.45, shadow=False, zorder=4
        )
        ax.text(6.8, yy + 0.08, prio, fontsize=7.0, fontweight="bold", color="#FBBF24", va="center", zorder=5)
        ax.text(9.8, yy + 0.08, label, fontsize=7.4, color="#E2E8F0", va="center", zorder=5)

    # 3B: Lead Agent StateGraph (Center)
    _add_shadow_box(
        ax, 36.2, 16.0, 26.6, 15.8, facecolor="#102238", edgecolor="#10B981", linewidth=1.5, shadow=False
    )
    ax.text(
        49.5,
        30.5,
        "Lead Agent (LangGraph StateGraph)" if not zh else "主控 Lead Agent (LangGraph 状态图)",
        ha="center",
        va="center",
        fontsize=9.5,
        fontweight="bold",
        color="#D1FAE5",
        zorder=5,
    )

    # Nodes inside StateGraph
    nodes = [
        (38.4, 26.6, 22.2, 2.2, "prepare_node (before_agent)", "#1E3A5F", "#38BDF8"),
        (38.4, 23.1, 22.2, 2.3, "agent_node (LLM astream + Router)", "#064E3B", "#34D399"),
        (38.4, 19.6, 10.4, 2.2, "tools_node", "#312E81", "#818CF8"),
        (50.2, 19.6, 10.4, 2.2, "finalize_node", "#3F2E18", "#F59E0B"),
    ]
    for nx, ny, nw, nh, nlabel, nbg, nedge in nodes:
        _add_shadow_box(ax, nx, ny, nw, nh, facecolor=nbg, edgecolor=nedge, linewidth=1.2, radius=0.55, shadow=False, zorder=4)
        ax.text(nx + nw / 2, ny + nh / 2, nlabel, ha="center", va="center", fontsize=7.7, fontweight="bold", color="#F8FAFC", zorder=5)

    _add_arrow(ax, (49.5, 26.6), (49.5, 25.4), color="#94A3B8", lw=1.4)
    _add_arrow(ax, (43.6, 23.1), (43.6, 21.8), color="#818CF8", style="<|-|>", lw=1.4)
    _add_arrow(ax, (55.4, 23.1), (55.4, 21.8), color="#FBBF24", lw=1.4)

    # Model Router strip at bottom of Lead Agent
    _add_shadow_box(
        ax, 38.0, 16.9, 23.0, 1.9, facecolor="#0F172A", edgecolor="#334155", linewidth=1.0, radius=0.45, shadow=False, zorder=4
    )
    ax.text(
        49.5,
        17.85,
        "Model Router: DeepSeek · Qwen · OpenAI · Ollama · Mock",
        ha="center",
        va="center",
        fontsize=7.0,
        color="#93C5FD",
        fontweight="bold",
        zorder=5,
    )

    # Arrow Middleware <-> Lead Agent
    _add_arrow(ax, (34.1, 24.0), (36.1, 24.0), color="#FBBF24", style="<|-|>", lw=1.8)

    # 3C: SubagentManager (Right)
    _add_shadow_box(
        ax, 65.0, 16.0, 30.2, 15.8, facecolor="#111F36", edgecolor="#38BDF8", linewidth=1.4, shadow=False
    )
    ax.text(
        80.1,
        30.5,
        "SubagentManager 主从并发调度器" if zh else "SubagentManager (Parallel Scheduler)",
        ha="center",
        va="center",
        fontsize=9.5,
        fontweight="bold",
        color="#E0F2FE",
        zorder=5,
    )
    ax.text(
        80.1,
        28.3,
        (
            "ThreadPoolExecutor + Semaphore 并发限流\n单任务超时熔断 · 取消回收 · 完整生命周期状态机"
            if zh
            else "ThreadPoolExecutor + Semaphore Concurrency Limit\nPer-Task Timeout · Cancellation · Lifecycle State Machine"
        ),
        ha="center",
        va="center",
        fontsize=7.6,
        color="#BAE6FD",
        linespacing=1.45,
        zorder=5,
    )

    # 3 Subagent profile cards
    profiles = (
        [
            ("Researcher", "网络检索\n网页抓取\n资料综合", "#0C4A6E", "#38BDF8"),
            ("Analyst", "沙箱 Python\n数据分析\nMCP 统计", "#064E3B", "#34D399"),
            ("General", "通用多步\n文件处理\n综合工具", "#312E81", "#A78BFA"),
        ]
        if zh
        else [
            ("Researcher", "Web Search\nPage Fetch\nSynthesis", "#0C4A6E", "#38BDF8"),
            ("Analyst", "Sandbox Code\nData Analysis\nMCP Stats", "#064E3B", "#34D399"),
            ("General", "Multi-Step\nFile & Tools\nGeneral Tasks", "#312E81", "#A78BFA"),
        ]
    )
    for idx, (pname, pdesc, pbg, pedge) in enumerate(profiles):
        px = 66.4 + idx * 9.35
        _add_shadow_box(ax, px, 19.6, 8.6, 6.8, facecolor=pbg, edgecolor=pedge, linewidth=1.2, radius=0.65, shadow=False, zorder=4)
        ax.text(px + 4.3, 25.1, pname, ha="center", va="center", fontsize=8.3, fontweight="bold", color="#F8FAFC", zorder=5)
        ax.text(px + 4.3, 22.1, pdesc, ha="center", va="center", fontsize=7.1, color="#E2E8F0", linespacing=1.4, zorder=5)

    # Lifecycle bar
    _add_shadow_box(
        ax, 66.4, 16.9, 27.4, 1.9, facecolor="#0F172A", edgecolor="#334155", linewidth=1.0, radius=0.45, shadow=False, zorder=4
    )
    ax.text(
        80.1,
        17.85,
        "PENDING > RUNNING > COMPLETED / FAILED / TIMED_OUT / CANCELLED",
        ha="center",
        va="center",
        fontsize=6.4,
        color="#7DD3FC",
        fontweight="bold",
        zorder=5,
    )

    # Arrow Lead Agent -> SubagentManager
    _add_arrow(ax, (62.9, 24.0), (64.9, 24.0), color="#38BDF8", style="<|-|>", lw=1.8)

    # ── Layer 4: Infrastructure, Extensions & Persistence ────────────────────
    _add_tag(
        ax,
        50.0,
        12.6,
        "LAYER 4 · 沙箱隔离、协议扩展与持久化基础设施" if zh else "LAYER 4 · SANDBOX, EXTENSIONS & PERSISTENCE INFRASTRUCTURE",
        bg="#1F2937",
        fg="#E5E7EB",
        edge="#64748B",
        ha="center",
        fontsize=7.5,
    )

    infra_cards = (
        [
            (
                "统一 Sandbox 沙箱",
                "Local | Docker Pool",
                "#0F292E",
                "#14B8A6",
                "#99F6E4",
                "• 虚拟路径映射：/mnt/workspace\n  /mnt/uploads · /mnt/outputs\n• 防路径穿越/符号链接/敏感环境变量\n• Docker CPU/内存/PID 限额与 TTL 回收",
            ),
            (
                "MCP 协议集成",
                "stdio · SSE · HTTP",
                "#1E1B3A",
                "#6366F1",
                "#C7D2FE",
                "• 基于官方 MCP Python SDK 接入\n• 独立 Task 持有会话，零跨任务泄漏\n• 内置 agentflow-demo 本地 MCP Server\n• 支持运行时热重载与工具动态转换",
            ),
            (
                "Skills 动态技能中心",
                "SKILL.md 按需加载",
                "#2D1B2E",
                "#D946EF",
                "#F5D0FE",
                "• 渐进式披露：启动仅注入轻量摘要\n• 运行期通过 load_skill 按需加载正文\n• 内置 deep-research / data-analysis\n  / report-writing，支持 UI 热开关",
            ),
            (
                "持久化与异步长期记忆",
                "SQLite | PostgreSQL",
                "#2B1E12",
                "#F97316",
                "#FED7AA",
                "• LangGraph Checkpointer 断点恢复\n• 会话元数据与历史快照持久化\n• 回合后防抖异步提取画像/偏好/事实\n• 去重入库 + 可选 Redis 读穿缓存",
            ),
        ]
        if zh
        else [
            (
                "Unified Sandbox",
                "Local | Docker Pool",
                "#0F292E",
                "#14B8A6",
                "#99F6E4",
                "• Virtual Paths: /mnt/workspace,\n  /mnt/uploads, /mnt/outputs\n• Anti-traversal, symlink & env hygiene\n• Docker CPU/RAM/PID limits & TTL reap",
            ),
            (
                "MCP Client Manager",
                "stdio · SSE · HTTP",
                "#1E1B3A",
                "#6366F1",
                "#C7D2FE",
                "• Official MCP Python SDK integration\n• Dedicated owner-task lifecycle safety\n• Built-in agentflow-demo MCP Server\n• Hot-reload & dynamic LangChain tools",
            ),
            (
                "Skills Registry",
                "Progressive SKILL.md",
                "#2D1B2E",
                "#D946EF",
                "#F5D0FE",
                "• Progressive disclosure (catalog first)\n• On-demand body via load_skill tool\n• Built-in deep-research, data-analysis\n  & report-writing with live UI toggles",
            ),
            (
                "Persistence & Memory",
                "SQLite | PostgreSQL",
                "#2B1E12",
                "#F97316",
                "#FED7AA",
                "• LangGraph Checkpointer & resume\n• Durable ThreadStore & checkpoints\n• Debounced async memory extraction\n• Deduplicated store + Redis cache",
            ),
        ]
    )

    card_w = 22.15
    gap = 1.8
    for idx, (ctitle, cbadge, cbg, cedge, cfg, cbody) in enumerate(infra_cards):
        cx = 3.0 + idx * (card_w + gap)
        _add_shadow_box(ax, cx, 1.5, card_w, 9.2, facecolor=cbg, edgecolor=cedge, linewidth=1.6, radius=1.0)
        ax.text(cx + 1.2, 9.2, ctitle, fontsize=9.8, fontweight="bold", color="#F8FAFC", va="center", zorder=4)
        _add_tag(ax, cx + card_w - 1.0, 9.2, cbadge, bg="#0F172A", fg=cfg, edge=cedge, ha="right", fontsize=6.6, pad=0.25)
        ax.text(cx + 1.2, 4.9, cbody, fontsize=7.45, color="#CBD5E1", va="center", linespacing=1.5, zorder=4)
        # Connector from Engine to each Infra pillar
        mid_x = cx + card_w / 2
        _add_arrow(ax, (mid_x, 14.4), (mid_x, 10.9), color=cedge, style="<|-|>", lw=1.7)

    fig.tight_layout(pad=0.3)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=220, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    render_architecture("en", DOCS_DIR / "architecture.png")
    render_architecture("zh", DOCS_DIR / "architecture_zh.png")
    print("Generated:", DOCS_DIR / "architecture.png")
    print("Generated:", DOCS_DIR / "architecture_zh.png")


if __name__ == "__main__":
    main()
