"""Async MCP client manager discovering and bridging MCP tools into LangChain StructuredTools."""

from __future__ import annotations

import asyncio
import inspect
import json
import keyword
import logging
import os
import re
import sys
from concurrent.futures import TimeoutError as FuturesTimeoutError
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx
from langchain_core.tools import BaseTool, StructuredTool
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel, ConfigDict, Field, create_model

from agentflow.config.settings import BACKEND_ROOT

logger = logging.getLogger(__name__)

_TOOL_NAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_SENSITIVE_ENV_RE = re.compile(
    r".*(API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PWD|PRIVATE_KEY|ACCESS_KEY|"
    r"CREDENTIAL|DATABASE_URL|POSTGRES_DSN|REDIS_URL|DSN|COOKIE|JWT).*",
    re.IGNORECASE,
)


class MCPServerConfig(BaseModel):
    """Configuration schema for a single MCP server entry in mcp_config.json."""

    transport: Literal["stdio", "sse", "streamable_http"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    url: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None
    enabled: bool = True
    description: str = ""


class MCPServerStatus(BaseModel):
    """Runtime connection state and discovered tool list for an MCP server."""

    name: str
    transport: str
    enabled: bool
    connected: bool = False
    description: str = ""
    tools: list[str] = Field(default_factory=list)
    error: str | None = None


@dataclass
class _ServerHandle:
    """Dedicated owner-task handle for a single MCP server connection."""

    name: str
    task: asyncio.Task[None]
    stop_event: asyncio.Event
    ready_event: asyncio.Event
    session: ClientSession | None = None
    status: MCPServerStatus | None = None
    tools: list[BaseTool] = field(default_factory=list)


def _sanitize_identifier(raw: str) -> str:
    cleaned = _TOOL_NAME_SAFE_RE.sub("_", raw).strip("_")
    return cleaned or "unnamed"


def _safe_field_name(raw_name: str, used: set[str]) -> str:
    """Produce a valid, non-reserved Pydantic field name avoiding leading underscores/keywords."""
    candidate = re.sub(r"[^a-zA-Z0-9_]", "_", raw_name).lstrip("_")
    if not candidate or candidate[0].isdigit() or keyword.iskeyword(candidate):
        candidate = f"arg_{candidate or 'param'}"
    if candidate in getattr(BaseModel, "model_fields", {}) or hasattr(BaseModel, candidate):
        candidate = f"arg_{candidate}"
    base = candidate
    suffix = 1
    while candidate in used:
        suffix += 1
        candidate = f"{base}_{suffix}"
    used.add(candidate)
    return candidate


def _json_schema_to_python_type(schema: dict[str, Any]) -> Any:
    """Map a JSON Schema property specification to a Python type annotation for Pydantic v2."""
    if not isinstance(schema, dict):
        return Any

    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        subtypes = [_json_schema_to_python_type(s) for s in schema["anyOf"] if isinstance(s, dict)]
        non_null = [t for t in subtypes if t is not type(None)]
        has_null = any(t is type(None) for t in subtypes)
        if not non_null:
            return Any
        base = non_null[0] if len(non_null) == 1 else Any
        return (base | None) if has_null else base

    json_type = schema.get("type")
    if isinstance(json_type, list):
        has_null = "null" in json_type
        non_null_types = [t for t in json_type if t != "null"]
        base = (
            _json_schema_to_python_type({**schema, "type": non_null_types[0]})
            if non_null_types
            else Any
        )
        return (base | None) if has_null else base

    if json_type == "null":
        return type(None)
    if json_type == "string":
        return str
    if json_type == "integer":
        return int
    if json_type == "number":
        return float
    if json_type == "boolean":
        return bool
    if json_type == "array":
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            item_type = _json_schema_to_python_type(item_schema)
            return list[item_type]  # type: ignore[valid-type]
        return list[Any]
    if json_type == "object":
        return dict[str, Any]
    return Any


def _build_args_model(
    tool_name: str,
    input_schema: dict[str, Any] | None,
) -> tuple[type[BaseModel], dict[str, str]]:
    """Construct a Pydantic v2 BaseModel from MCP JSON Schema + safe_name -> wire_name map."""
    schema = input_schema if isinstance(input_schema, dict) else {}
    properties = schema.get("properties")
    required_fields = set(schema.get("required") or [])
    model_name = f"MCPArgs_{_sanitize_identifier(tool_name)}"

    if not isinstance(properties, dict) or not properties:
        return create_model(model_name), {}

    used_names: set[str] = set()
    field_to_wire: dict[str, str] = {}
    fields: dict[str, tuple[Any, Any]] = {}

    for prop_name, prop_schema in properties.items():
        if not isinstance(prop_name, str) or not prop_name:
            continue
        if not isinstance(prop_schema, dict):
            prop_schema = {}

        safe_name = _safe_field_name(prop_name, used_names)
        field_to_wire[safe_name] = prop_name
        alias_kw = {"alias": prop_name} if safe_name != prop_name else {}

        py_type = _json_schema_to_python_type(prop_schema)
        description = prop_schema.get("description")
        if prop_name in required_fields:
            field_info = Field(..., description=description, **alias_kw)
            fields[safe_name] = (py_type, field_info)
        else:
            default = prop_schema.get("default", None)
            optional_type = py_type if default is not None else (py_type | None)
            fields[safe_name] = (
                optional_type,
                Field(default=default, description=description, **alias_kw),
            )

    model = create_model(
        model_name,
        __config__=ConfigDict(populate_by_name=True),
        **fields,  # type: ignore[call-overload]
    )
    return model, field_to_wire


def _format_mcp_result(result: Any) -> str:
    """Convert an MCP CallToolResult into a clean UTF-8 string for LLM consumption."""
    parts: list[str] = []
    content_items = getattr(result, "content", None) or []
    for item in content_items:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(str(text))
        elif hasattr(item, "model_dump"):
            parts.append(json.dumps(item.model_dump(), ensure_ascii=False))
        else:
            parts.append(str(item))

    if not parts:
        structured = getattr(result, "structured_content", None)
        if structured is None:
            structured = getattr(result, "structuredContent", None)
        if structured is not None:
            parts.append(json.dumps(structured, ensure_ascii=False))

    combined = "\n".join(parts).strip()
    is_error = bool(
        getattr(result, "is_error", False) or getattr(result, "isError", False)
    )
    if is_error:
        return f"MCP Tool Error: {combined or 'Unknown error'}"
    return combined or "(empty result)"


class MCPManager:
    """Manages MCP server lifecycles in per-server owner tasks and bridges tools to LangChain."""

    def __init__(
        self,
        config_path: str | Path,
        *,
        connect_timeout_seconds: float = 15.0,
        call_timeout_seconds: float = 60.0,
    ) -> None:
        self.config_path = Path(config_path)
        self.connect_timeout_seconds = connect_timeout_seconds
        self.call_timeout_seconds = call_timeout_seconds

        self._lifecycle_lock = asyncio.Lock()
        self._configs: dict[str, MCPServerConfig] = {}
        self._statuses: dict[str, MCPServerStatus] = {}
        self._handles: dict[str, _ServerHandle] = {}
        self._tools: list[BaseTool] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    def _load_config(self) -> dict[str, MCPServerConfig]:
        if not self.config_path.exists():
            logger.info(
                "MCP config file not found at %s; starting with zero MCP servers.",
                self.config_path,
            )
            return {}

        with self.config_path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)

        servers_raw = raw.get("servers", {}) if isinstance(raw, dict) else {}
        parsed: dict[str, MCPServerConfig] = {}
        for name, cfg in servers_raw.items():
            if isinstance(cfg, dict):
                parsed[name] = MCPServerConfig.model_validate(cfg)
        return parsed

    @staticmethod
    def _resolve_stdio_command(command: str) -> str:
        """Substitute active venv interpreter when config specifies 'python' or 'python3'."""
        if command.strip().lower() in {"python", "python3"}:
            return sys.executable
        return command

    @staticmethod
    def _build_stdio_env(extra_env: dict[str, str]) -> dict[str, str]:
        """Build sanitized stdio subprocess env, stripping host secrets while allowing cfg.env."""
        env = {k: v for k, v in os.environ.items() if not _SENSITIVE_ENV_RE.match(k)}
        backend_str = str(BACKEND_ROOT)
        existing_pythonpath = env.get("PYTHONPATH", "")
        if backend_str not in existing_pythonpath.split(os.pathsep):
            env["PYTHONPATH"] = (
                f"{backend_str}{os.pathsep}{existing_pythonpath}"
                if existing_pythonpath
                else backend_str
            )
        env.update(extra_env)
        return env

    async def _open_transport(
        self,
        stack: AsyncExitStack,
        cfg: MCPServerConfig,
    ) -> tuple[Any, Any]:
        if cfg.transport == "stdio":
            if not cfg.command:
                raise ValueError("MCP stdio server requires a non-empty 'command'")
            resolved_cmd = self._resolve_stdio_command(cfg.command)
            params = StdioServerParameters(
                command=resolved_cmd,
                args=cfg.args,
                env=self._build_stdio_env(cfg.env),
                cwd=cfg.cwd or str(BACKEND_ROOT),
            )
            read, write = await stack.enter_async_context(stdio_client(params))
            return read, write

        if cfg.transport == "sse":
            if not cfg.url:
                raise ValueError("MCP sse server requires a non-empty 'url'")
            from mcp.client.sse import sse_client

            sig = inspect.signature(sse_client)
            sse_kwargs: dict[str, Any] = {}
            if cfg.headers:
                if "headers" in sig.parameters:
                    sse_kwargs["headers"] = cfg.headers
                elif "http_client" in sig.parameters:
                    http_client = await stack.enter_async_context(
                        httpx.AsyncClient(headers=cfg.headers)
                    )
                    sse_kwargs["http_client"] = http_client
            read, write = await stack.enter_async_context(sse_client(cfg.url, **sse_kwargs))
            return read, write

        if cfg.transport == "streamable_http":
            if not cfg.url:
                raise ValueError("MCP streamable_http server requires a non-empty 'url'")
            import mcp.client.streamable_http as sh_mod

            sh_client_fn = (
                getattr(sh_mod, "streamable_http_client", None)
                or sh_mod.streamablehttp_client
            )
            sig = inspect.signature(sh_client_fn)
            sh_kwargs: dict[str, Any] = {}
            if cfg.headers:
                if "http_client" in sig.parameters and "headers" not in sig.parameters:
                    http_client = await stack.enter_async_context(
                        httpx.AsyncClient(headers=cfg.headers)
                    )
                    sh_kwargs["http_client"] = http_client
                elif "headers" in sig.parameters:
                    sh_kwargs["headers"] = cfg.headers
            streams = await stack.enter_async_context(sh_client_fn(cfg.url, **sh_kwargs))
            return streams[0], streams[1]

        raise ValueError(f"Unsupported MCP transport: '{cfg.transport}'")

    def _wrap_mcp_tool(
        self,
        server_name: str,
        session: ClientSession,
        mcp_tool: Any,
    ) -> BaseTool:
        raw_tool_name = str(getattr(mcp_tool, "name", "tool"))
        lc_tool_name = (
            f"mcp__{_sanitize_identifier(server_name)}__{_sanitize_identifier(raw_tool_name)}"
        )
        description = (
            getattr(mcp_tool, "description", None)
            or f"MCP tool '{raw_tool_name}' from server '{server_name}'."
        )
        input_schema = getattr(mcp_tool, "input_schema", None)
        if input_schema is None:
            input_schema = getattr(mcp_tool, "inputSchema", None)
        args_model, field_to_wire = _build_args_model(lc_tool_name, input_schema)

        async def _acall(**kwargs: Any) -> str:
            wire_args: dict[str, Any] = {}
            for key, value in kwargs.items():
                if value is None:
                    continue
                wire_key = field_to_wire.get(key, key)
                wire_args[wire_key] = value
            try:
                result = await asyncio.wait_for(
                    session.call_tool(raw_tool_name, arguments=wire_args),
                    timeout=self.call_timeout_seconds,
                )
                return _format_mcp_result(result)
            except TimeoutError:
                return (
                    f"MCP Tool Error ({lc_tool_name}): "
                    f"timed out after {self.call_timeout_seconds}s"
                )
            except Exception as exc:  # noqa: BLE001
                return f"MCP Tool Error ({lc_tool_name}): {exc}"

        def _sync_call(**kwargs: Any) -> str:
            loop = self._loop
            if loop is None or loop.is_closed() or not loop.is_running():
                return (
                    f"MCP Tool Error ({lc_tool_name}): "
                    "MCP manager event loop is not running"
                )
            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None

            if running_loop is loop:
                return (
                    f"MCP Tool Error ({lc_tool_name}): "
                    "cannot invoke async MCP tool synchronously from the active event loop; use ainvoke()"
                )

            future = asyncio.run_coroutine_threadsafe(_acall(**kwargs), loop)
            try:
                return future.result(timeout=self.call_timeout_seconds + 5.0)
            except FuturesTimeoutError:
                future.cancel()
                return (
                    f"MCP Tool Error ({lc_tool_name}): "
                    f"timed out after {self.call_timeout_seconds}s"
                )
            except Exception as exc:  # noqa: BLE001
                return f"MCP Tool Error ({lc_tool_name}): {exc}"

        return StructuredTool(
            name=lc_tool_name,
            description=description,
            args_schema=args_model,
            func=_sync_call,
            coroutine=_acall,
        )

    async def _server_owner_task(
        self,
        name: str,
        cfg: MCPServerConfig,
        ready_event: asyncio.Event,
        stop_event: asyncio.Event,
        holder: dict[str, Any],
    ) -> None:
        """Own a single MCP server's AsyncExitStack enter AND exit in the same asyncio.Task."""
        stack = AsyncExitStack()
        try:
            async with stack:
                read, write = await self._open_transport(stack, cfg)
                session = await stack.enter_async_context(ClientSession(read, write))
                await asyncio.wait_for(
                    session.initialize(),
                    timeout=self.connect_timeout_seconds,
                )
                list_resp = await asyncio.wait_for(
                    session.list_tools(),
                    timeout=self.connect_timeout_seconds,
                )
                discovered_tools = list(getattr(list_resp, "tools", []) or [])

                wrapped_tools: list[BaseTool] = []
                tool_names: list[str] = []
                for mcp_tool in discovered_tools:
                    try:
                        lc_tool = self._wrap_mcp_tool(name, session, mcp_tool)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Skipping malformed MCP tool on server '%s': %s",
                            name,
                            exc,
                        )
                        continue
                    wrapped_tools.append(lc_tool)
                    tool_names.append(lc_tool.name)

                holder["session"] = session
                holder["tools"] = wrapped_tools
                holder["status"] = MCPServerStatus(
                    name=name,
                    transport=cfg.transport,
                    enabled=True,
                    connected=True,
                    description=cfg.description,
                    tools=tool_names,
                )
                ready_event.set()
                await stop_event.wait()
        except asyncio.CancelledError:
            if not ready_event.is_set():
                holder["status"] = MCPServerStatus(
                    name=name,
                    transport=cfg.transport,
                    enabled=True,
                    connected=False,
                    description=cfg.description,
                    error="Connection cancelled",
                )
                ready_event.set()
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to connect MCP server '%s': %s", name, exc)
            holder["status"] = MCPServerStatus(
                name=name,
                transport=cfg.transport,
                enabled=True,
                connected=False,
                description=cfg.description,
                tools=[],
                error=str(exc),
            )
            ready_event.set()

    async def _connect_single(
        self,
        name: str,
        cfg: MCPServerConfig,
    ) -> tuple[MCPServerStatus, list[BaseTool]]:
        if not cfg.enabled:
            return (
                MCPServerStatus(
                    name=name,
                    transport=cfg.transport,
                    enabled=False,
                    connected=False,
                    description=cfg.description,
                ),
                [],
            )

        ready_event = asyncio.Event()
        stop_event = asyncio.Event()
        holder: dict[str, Any] = {}
        task = asyncio.create_task(
            self._server_owner_task(name, cfg, ready_event, stop_event, holder),
            name=f"agentflow-mcp-{name}",
        )

        try:
            await asyncio.wait_for(ready_event.wait(), timeout=self.connect_timeout_seconds)
        except TimeoutError:
            stop_event.set()
            task.cancel()
            try:
                await asyncio.wait_for(task, timeout=2.0)
            except (TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                logger.debug("MCP owner task '%s' stopped after connect timeout", name)
            return (
                MCPServerStatus(
                    name=name,
                    transport=cfg.transport,
                    enabled=True,
                    connected=False,
                    description=cfg.description,
                    error=f"Connection timed out after {self.connect_timeout_seconds}s",
                ),
                [],
            )

        status = holder.get("status")
        if status is None or not status.connected:
            try:
                await asyncio.wait_for(task, timeout=2.0)
            except (TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                task.cancel()
            return (
                status
                or MCPServerStatus(
                    name=name,
                    transport=cfg.transport,
                    enabled=True,
                    connected=False,
                    description=cfg.description,
                    error="Unknown MCP connection failure",
                ),
                [],
            )

        tools: list[BaseTool] = holder.get("tools", [])
        self._handles[name] = _ServerHandle(
            name=name,
            task=task,
            stop_event=stop_event,
            ready_event=ready_event,
            session=holder.get("session"),
            status=status,
            tools=tools,
        )
        return status, tools

    async def _close_unlocked(self) -> None:
        handles = list(self._handles.values())
        self._handles.clear()
        self._tools.clear()
        self._statuses.clear()

        for handle in reversed(handles):
            handle.stop_event.set()
            try:
                await asyncio.wait_for(handle.task, timeout=5.0)
            except TimeoutError:
                handle.task.cancel()
                try:
                    await asyncio.wait_for(handle.task, timeout=2.0)
                except (TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                    logger.debug("Forced cancellation of MCP owner task '%s'", handle.name)
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.debug("Error closing MCP owner task '%s'", handle.name, exc_info=True)

    async def _connect_all_unlocked(self) -> list[MCPServerStatus]:
        await self._close_unlocked()
        self._loop = asyncio.get_running_loop()
        self._configs = self._load_config()

        statuses: list[MCPServerStatus] = []
        all_tools: list[BaseTool] = []

        for name, cfg in self._configs.items():
            status, tools = await self._connect_single(name, cfg)
            self._statuses[name] = status
            statuses.append(status)
            all_tools.extend(tools)

        self._tools = all_tools
        return statuses

    async def connect_all(self) -> list[MCPServerStatus]:
        """Load config and connect to all enabled MCP servers with per-server error isolation."""
        async with self._lifecycle_lock:
            return await self._connect_all_unlocked()

    async def reload(self) -> list[MCPServerStatus]:
        """Safely stop active server tasks, re-read config, and reconnect all servers."""
        async with self._lifecycle_lock:
            return await self._connect_all_unlocked()

    def get_tools(self) -> list[BaseTool]:
        """Return all currently discovered LangChain StructuredTools across connected servers."""
        return list(self._tools)

    def list_servers(self) -> list[MCPServerStatus]:
        """Return runtime status for every configured MCP server."""
        return list(self._statuses.values())

    async def close(self) -> None:
        """Safely shut down all MCP server owner tasks (safe to call from any asyncio task)."""
        async with self._lifecycle_lock:
            await self._close_unlocked()
