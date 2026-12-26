"""Deterministic Mock/Demo ChatModel for keyless interactive demos and automated tests."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from typing import Any
from uuid import uuid4

from langchain_core.callbacks import (
    AsyncCallbackManagerForLLMRun,
    CallbackManagerForLLMRun,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import Field


class MockDemoChatModel(BaseChatModel):
    """Rule-driven ChatModel that exercises planning, subagents, sandbox, skills, clarification, and memory."""

    model_name: str = "agentflow-demo-v1"
    bound_tool_names: list[str] = Field(default_factory=list)
    chunk_size: int = 12

    @property
    def _llm_type(self) -> str:
        return "agentflow-mock-demo"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable:
        names: list[str] = []
        for tool in tools:
            if isinstance(tool, BaseTool):
                names.append(tool.name)
            elif isinstance(tool, dict):
                names.append(tool.get("name") or tool.get("function", {}).get("name", ""))
            elif callable(tool):
                names.append(getattr(tool, "__name__", ""))
        return self.model_copy(update={"bound_tool_names": [n for n in names if n]})

    def _has_tool(self, name: str) -> bool:
        return name in self.bound_tool_names

    def _decide_response(self, messages: list[BaseMessage]) -> AIMessage:
        system_text = "\n".join(
            str(m.content) for m in messages if isinstance(m, SystemMessage)
        ).lower()
        human_indices = [idx for idx, m in enumerate(messages) if isinstance(m, HumanMessage)]
        human_messages = [str(messages[idx].content) for idx in human_indices]
        last_human_idx = human_indices[-1] if human_indices else -1
        # Only inspect tool calls from the CURRENT user turn so multi-turn chats execute fresh steps.
        tool_messages = [
            m for m in messages[last_human_idx + 1 :] if isinstance(m, ToolMessage)
        ]
        latest_human = human_messages[-1] if human_messages else ""
        latest_lower = latest_human.lower()

        # 1. Long-term memory extraction prompt detection
        if "extract structured long-term memories" in system_text or "memory_extraction_schema" in system_text:
            items: list[dict[str, Any]] = []
            combined = " ".join(human_messages)
            if "python" in combined.lower() or "langgraph" in combined.lower():
                items.append(
                    {
                        "category": "profile",
                        "key": "tech_stack",
                        "content": "User works with Python, LangGraph, and AI Agent architectures.",
                        "confidence": 0.92,
                    }
                )
            if "中文" in combined or any("\u4e00" <= ch <= "\u9fff" for ch in combined):
                items.append(
                    {
                        "category": "preference",
                        "key": "response_language",
                        "content": "Prefers concise technical explanations in Chinese.",
                        "confidence": 0.90,
                    }
                )
            if not items:
                items.append(
                    {
                        "category": "fact",
                        "key": "recent_topic",
                        "content": f"Recently discussed: {latest_human[:120]}",
                        "confidence": 0.75,
                    }
                )
            return AIMessage(content=json.dumps({"memories": items}, ensure_ascii=False))

        # 2. Context compression summary prompt detection
        if "compress conversation history" in system_text or "context_summary_request" in system_text:
            return AIMessage(
                content=(
                    "[Compressed Context Summary] Earlier turns established the user's goal, "
                    "ran initial exploration tools, and preserved key intermediate findings."
                )
            )

        # 3. Subagent execution context (never re-dispatches subagents)
        if "subagent profile:" in system_text:
            if not tool_messages and self._has_tool("write_file") and "analyst" in system_text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {
                                "path": "/mnt/workspace/analysis_note.txt",
                                "content": f"Subagent analysis for task: {latest_human}\nMock workflow only. No measurements were taken.\n",
                            },
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            return AIMessage(
                content=(
                    f"Completed subagent investigation for: {latest_human}. "
                    "Key findings: modular LangGraph orchestration with decoupled SSE streaming, "
                    "parallel ThreadPoolExecutor subagents, and sandboxed artifact output. Mock workflow only."
                )
            )

        # 4. Intentional loop trigger for testing LoopDetectionMiddleware
        if ("trigger_loop" in latest_lower or "死循环测试" in latest_lower) and self._has_tool("list_dir"):
            if len(tool_messages) < 5:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "list_dir",
                            "args": {"path": "/mnt/workspace"},
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            return AIMessage(
                content="Detected repeated tool invocation via LoopDetectionMiddleware and safely pivoted to final summary."
            )

        # 5. Clarification workflow trigger
        if (
            any(k in latest_lower for k in ("clarify", "澄清", "方案设计", "帮我规划"))
            and self._has_tool("ask_clarification")
        ):
            clarification_done = any(
                getattr(m, "name", "") == "ask_clarification" for m in tool_messages
            )
            if not clarification_done:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "ask_clarification",
                            "args": {
                                "question": "为了更精准地完成任务，请确认您优先关注哪个方向？",
                                "options": [
                                    "深度架构调研报告（含对比表格）",
                                    "数据分析与可运行脚本输出",
                                    "快速精简要点总结",
                                ],
                            },
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            answer_msg = next(
                (str(m.content) for m in reversed(tool_messages) if getattr(m, "name", "") == "ask_clarification"),
                "",
            )
            return AIMessage(
                content=(
                    f"已收到您的澄清确认（`{answer_msg}`）。\n\n"
                    "### 执行结果\n"
                    "- 已从 LangGraph Checkpointer 断点无缝恢复执行\n"
                    "- 已按您的偏好完成任务规划与结构化输出\n"
                )
            )

        # 6. Deep research / multi-agent collaborative demo
        if any(k in latest_lower for k in ("research", "调研", "对比", "多智能体", "分析", "report", "报告")):
            used_tools = [getattr(m, "name", "") for m in tool_messages]
            outcomes = {m.name: str(m.content) for m in tool_messages}
            skill_ok = outcomes.get("load_skill", "").startswith("# Skill Loaded:")
            write_ok = outcomes.get("write_file", "").startswith("Successfully wrote")
            collaboration = "由主智能体独立处理"
            worker_ok = True
            if "dispatch_subagents" in outcomes:
                try:
                    workers = json.loads(outcomes["dispatch_subagents"])["subagents"]
                    worker_ok = bool(workers) and all(w["status"] == "completed" for w in workers)
                    collaboration = "、".join(f"{w['profile']} ({w['status']})" for w in workers)
                except (TypeError, KeyError, ValueError):
                    worker_ok = False
                    collaboration = "子任务结果不可用"
            if "update_plan" not in used_tools and self._has_tool("update_plan"):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "update_plan",
                            "args": {
                                "steps": [
                                    {"id": "1", "title": "加载深度研究技能并拆解子任务", "status": "in_progress"},
                                    {"id": "2", "title": "执行分析并汇总结果", "status": "pending"},
                                    {"id": "3", "title": "在隔离沙箱生成结构化报告产物", "status": "pending"},
                                ]
                            },
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            if "load_skill" not in used_tools and self._has_tool("load_skill"):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "load_skill",
                            "args": {"skill_name": "deep-research"},
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            if "dispatch_subagents" not in used_tools and self._has_tool("dispatch_subagents"):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "dispatch_subagents",
                            "args": {
                                "tasks": [
                                    {
                                        "profile": "researcher",
                                        "title": "架构与生态调研",
                                        "instruction": f"Research key patterns and trade-offs for: {latest_human}",
                                    },
                                    {
                                        "profile": "analyst",
                                        "title": "沙箱数据对比分析",
                                        "instruction": f"Analyze quantitative metrics and write notes for: {latest_human}",
                                    },
                                ]
                            },
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            if "write_file" not in used_tools and self._has_tool("write_file"):
                report_md = (
                    f"# AgentFlow 深度协作分析报告\n\n"
                    f"## 任务目标\n{latest_human}\n\n"
                    f"## 核心结论\n"
                    f"1. **分层解耦架构**：FastAPI 网关与 LangGraph 执行引擎通过事件总线解耦，SSE 实时推送执行轨迹。\n"
                    f"2. **本次执行（Mock）**：{collaboration}。\n"
                    f"3. **沙箱安全隔离**：通过 `/mnt/outputs` 虚拟路径映射持久化本报告产物。\n"
                )
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {
                                "path": "/mnt/outputs/research_report.md",
                                "content": report_md,
                            },
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            plan_updates = [m for m in tool_messages if getattr(m, "name", "") == "update_plan"]
            if len(plan_updates) < 2 and self._has_tool("update_plan"):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "update_plan",
                            "args": {
                                "steps": [
                                    {"id": "1", "title": "加载深度研究技能并拆解子任务", "status": "completed" if skill_ok else "failed"},
                                    {"id": "2", "title": "执行分析并汇总结果", "status": "completed" if worker_ok else "failed"},
                                    {"id": "3", "title": "在隔离沙箱生成结构化报告产物", "status": "completed" if write_ok else "failed"},
                                ]
                            },
                            "id": f"call_{uuid4().hex[:8]}",
                        }
                    ],
                )
            skill = "已加载" if skill_ok else "未成功加载"
            artifact = "\x60/mnt/outputs/research_report.md\x60" if write_ok else "未确认写入成功"
            return AIMessage(
                content=(
                    f"## AgentFlow 执行报告 · Mock\n\n"
                    f"任务「{latest_human}」仅演示工作流，未开展真实模型调研。\n\n"
                    f"1. **技能**：{skill} \x60deep-research\x60。\n"
                    f"2. **分析**：{collaboration}。\n"
                    f"3. **输出产物**：{artifact}。\n"
                )
            )

        # 7. Default direct helpful response
        return AIMessage(
            content=(
                f"你好！我是 **AgentFlow**（当前运行在内置 `mock` 演示模式，无需外部 API Key）。\n\n"
                f"收到你的消息：「{latest_human}」\n\n"
                f"你可以输入包含以下关键词的指令来体验全链路能力：\n"
                f"- 包含 **「调研 / 分析 / 报告」**：触发任务规划 → Skills 加载 → 多子智能体并行调度 → 沙箱产物生成\n"
                f"- 包含 **「澄清 / 方案设计」**：触发 LangGraph `interrupt()` 人工澄清挂起与断点续跑\n"
                f"- 包含 **「死循环测试」**：触发 `LoopDetectionMiddleware` 滑动窗口检测与熔断\n"
            )
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        ai_msg = self._decide_response(messages)
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        ai_msg = self._decide_response(messages)
        if ai_msg.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(content="", tool_calls=ai_msg.tool_calls)
            )
            return
        text = str(ai_msg.content)
        for idx in range(0, len(text), self.chunk_size):
            piece = text[idx : idx + self.chunk_size]
            if run_manager:
                run_manager.on_llm_new_token(piece)
            yield ChatGenerationChunk(message=AIMessageChunk(content=piece))

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        ai_msg = self._decide_response(messages)
        if ai_msg.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(content="", tool_calls=ai_msg.tool_calls)
            )
            return
        text = str(ai_msg.content)
        for idx in range(0, len(text), self.chunk_size):
            piece = text[idx : idx + self.chunk_size]
            if run_manager:
                await run_manager.on_llm_new_token(piece)
            yield ChatGenerationChunk(message=AIMessageChunk(content=piece))
