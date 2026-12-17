"""CLI entrypoints for running AgentFlow Gateway and standalone Engine worker."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

import uvicorn

from agentflow.config.settings import load_settings
from agentflow.engine.runner import EngineRuntime


def _configure_logging(level: str) -> None:
    numeric = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


def run_gateway(argv: list[str] | None = None) -> None:
    """Launch the AgentFlow FastAPI Gateway via Uvicorn."""
    parser = argparse.ArgumentParser(
        prog="agentflow-gateway",
        description="Run the AgentFlow FastAPI Gateway & SSE server.",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("AGENTFLOW_HOST", "0.0.0.0"),
        help="Bind host (default: AGENTFLOW_HOST or 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("AGENTFLOW_PORT", "8000")),
        help="Bind port (default: AGENTFLOW_PORT or 8000)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        default=os.getenv("AGENTFLOW_RELOAD", "").lower() in {"1", "true", "yes"},
        help="Enable Uvicorn auto-reload for local development",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("AGENTFLOW_LOG_LEVEL", "info"),
        help="Uvicorn log level (default: info)",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Optional path to AgentFlow YAML config file (sets AGENTFLOW_CONFIG_PATH)",
    )
    args = parser.parse_args(argv)

    if args.config:
        os.environ["AGENTFLOW_CONFIG_PATH"] = args.config

    uvicorn.run(
        "agentflow.gateway.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level.lower(),
    )


def run_engine(argv: list[str] | None = None) -> None:
    """Launch the standalone AgentFlow Engine worker (distributed mode)."""
    parser = argparse.ArgumentParser(
        prog="agentflow-engine",
        description="Run the standalone AgentFlow LangGraph Execution Engine worker.",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Optional path to AgentFlow YAML config file",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("AGENTFLOW_LOG_LEVEL", "info"),
        help="Logging level (default: info)",
    )
    args = parser.parse_args(argv)

    _configure_logging(args.log_level)
    settings = load_settings(args.config)
    runtime = EngineRuntime(settings)

    try:
        asyncio.run(runtime.run_forever())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("AgentFlow Engine worker interrupted; exiting.")
        sys.exit(0)
