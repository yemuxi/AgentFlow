"""Loopback-only Mock demo. Install backend and frontend dependencies first."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

import uvicorn
from agentflow.config.settings import AgentFlowSettings
from agentflow.gateway.app import create_app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use pinned AgentFlow git objects for /deep",
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--ui", type=int, default=5173)
    parser.add_argument("--data", type=Path, default=Path(".agentflow/demo"))
    args = parser.parse_args()
    if args.offline:
        from evals.retrieval.offline import install_replay

        install_replay()
    root = Path(__file__).resolve().parent
    data = args.data.resolve() / ("offline" if args.offline else "public")
    data.mkdir(parents=True, exist_ok=True)
    settings = AgentFlowSettings()
    settings.persistence.sqlite_path = str(data / "demo.db")
    settings.sandbox.workspace_root = str(data / "threads")
    settings.mcp.config_path = str(data / "disabled.json")
    node = shutil.which("node")
    vite = root / "frontend/node_modules/vite/bin/vite.js"
    if not node or not vite.exists():
        parser.error("Install Node and run npm ci in frontend first")
    env = dict(os.environ, VITE_API_TARGET=f"http://127.0.0.1:{args.port}")
    with subprocess.Popen(
        [
            node,
            str(vite),
            "--host",
            "127.0.0.1",
            "--port",
            str(args.ui),
            "--strictPort",
        ],
        cwd=root / "frontend",
        env=env,
    ) as ui:
        try:
            uvicorn.run(create_app(settings), host="127.0.0.1", port=args.port)
        finally:
            ui.terminate()


if __name__ == "__main__":
    main()
