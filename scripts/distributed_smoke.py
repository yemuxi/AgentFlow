"""Validate the distributed runtime using isolated Docker databases and two Python processes."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import redis

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, env=None):
    return subprocess.check_output(
        ["docker", *args], cwd=ROOT, text=True, encoding="utf-8", env=env, timeout=90
    ).strip()


def database(stack, network, image, port, **variables):
    args = [item for key in variables for item in ("-e", key)]
    identifier = docker(
        "run",
        "--pull=never",
        "--detach",
        "--rm",
        "--network",
        network,
        "--publish",
        f"127.0.0.1::{port}",
        *args,
        image,
        env={**os.environ, **variables},
    )
    stack.callback(docker, "stop", "--time", "3", identifier)
    return int(docker("port", identifier, str(port)).split(":")[-1])


def wait_for(check, timeout=60):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            if check():
                return
        except (httpx.TransportError, psycopg.OperationalError, redis.ConnectionError):
            pass
        time.sleep(0.25)
    raise TimeoutError(f"Service unavailable after {timeout} seconds")


def service(kind):
    import uvicorn
    from agentflow.config.settings import AgentFlowSettings
    from agentflow.engine.runner import EngineRuntime
    from agentflow.gateway.app import create_app

    settings = AgentFlowSettings.model_validate_json(os.environ["AF_SMOKE_SETTINGS"])
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as loop:
        if kind == "engine":
            loop.run(EngineRuntime(settings).run_forever())
        else:
            config = uvicorn.Config(
                create_app(settings),
                host="127.0.0.1",
                port=int(os.environ["AF_SMOKE_PORT"]),
                log_level="warning",
            )
            loop.run(uvicorn.Server(config).serve())


@contextmanager
def process(kind, settings, port):
    env = dict(os.environ, AF_SMOKE_SETTINGS=json.dumps(settings), AF_SMOKE_PORT=str(port))
    with subprocess.Popen([sys.executable, __file__, "--service", kind], env=env) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


@contextmanager
def pair(settings):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with (
        process("gateway", settings, port) as gateway,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/", trust_env=False, timeout=30
        ) as client,
    ):

        def ready():
            if gateway.poll() is not None:
                raise RuntimeError("Gateway terminated before health check")
            health = client.get("health").raise_for_status().json()
            return health["mode"] == "distributed" and health["checkpointer"] == "postgres"

        wait_for(ready)
        with process("engine", settings, port):
            yield client


def submit(client, thread, payload, status="completed"):
    route = "resume" if "answer" in payload else "runs"
    request = client.post(f"{thread}/{route}", json=payload).raise_for_status().json()
    run_id = request["run_id"]
    deadline = time.monotonic() + 60
    with client.stream("GET", f"{thread}/stream?replay=true") as stream:
        stream.raise_for_status()
        for line in stream.iter_lines():
            if time.monotonic() > deadline:
                raise TimeoutError("Missing terminal SSE event")
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            if event["run_id"] == run_id and event["type"] == "done":
                if event["data"]["status"] != status:
                    raise AssertionError(event["data"]["status"])
                break
        else:
            raise AssertionError("Missing terminal SSE event")
    trace = client.get("traces").raise_for_status().json()["runs"][0]
    if trace["run_id"] != run_id or trace["status"] != status:
        raise AssertionError("Trace and SSE disagree")
    return trace


def check(settings):
    with pair(settings) as client:
        thread = "threads/" + client.post("threads", json={}).raise_for_status().json()["thread_id"]
        base = client.post("knowledge", json={"name": "Smoke"}).raise_for_status().json()["base_id"]
        client.post(
            f"knowledge/{base}/documents",
            files={"file": ("storage.md", b"Redis transports the ALBATROSS fixture.")},
        ).raise_for_status()
        submit(client, thread, {"message": "/calc 6 * 7"})
        snapshot = client.get(thread).raise_for_status().json()
        if snapshot["messages"][-1]["content"] != "42":
            raise AssertionError("Calculation did not reach gateway")
        submit(client, thread, {"message": f"/kb {base}"}, "interrupted")
        print("PASS calculation, SSE, clarification interrupt", flush=True)

    with pair(settings) as client:
        snapshot = client.get(thread).raise_for_status().json()
        if not snapshot["pending_clarification"]:
            raise AssertionError("Missing interrupt after process restart")
        trace = submit(client, thread, {"answer": "Redis"})
        if not any(span.get("tool") == "knowledge_search" for span in trace["spans"]):
            raise AssertionError("Missing knowledge tool span")
        snapshot = client.get(thread).raise_for_status().json()
        if "ALBATROSS" not in snapshot["messages"][-1]["content"]:
            raise AssertionError("Shared knowledge index not retrieved")
        if "ALBATROSS" in json.dumps(trace):
            raise AssertionError("Trace retained private document contents")
        print(
            "PASS restart, checkpoint resume, document search, trace redaction",
            flush=True,
        )

        trace = submit(client, thread, {"message": "Research and compare task queues"})
        if trace["agent_count"] < 3 or trace["route"] != "MULTI_AGENT":
            raise AssertionError("Agent dispatch missing from PostgreSQL trace")
        if client.get("traces?user_id=other").raise_for_status().json()["runs"]:
            raise AssertionError("Cross-owner trace visible")
        if client.get("knowledge?user_id=other").raise_for_status().json()["bases"]:
            raise AssertionError("Cross-owner knowledge base visible")
        print("PASS multi-agent task and owner-scoped histories", flush=True)


def main(pg):
    docker("compose", "config", "-q")
    docker(
        "compose",
        "-f",
        "docker-compose.yml",
        "-f",
        "docker-compose.sandbox.yml",
        "config",
        "-q",
    )
    print("PASS both Compose configurations", flush=True)
    with ExitStack() as stack:
        path = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        name = "agentflow-smoke-" + uuid4().hex
        network = docker("network", "create", name)
        stack.callback(docker, "network", "rm", network)
        port = database(stack, network, "redis:7-alpine", 6379)
        password = secrets.token_hex(20)
        pg_port = database(
            stack, network, f"postgres:{pg}-alpine", 5432, POSTGRES_PASSWORD=password
        )
        dsn = f"postgresql://postgres:{password}@127.0.0.1:{pg_port}/postgres"
        url = f"redis://127.0.0.1:{port}/0"
        bus = redis.Redis.from_url(url, socket_connect_timeout=2)
        stack.callback(bus.close)
        wait_for(bus.ping)

        def pg_ready():
            with psycopg.connect(dsn, connect_timeout=2) as conn:
                return conn.execute("SELECT 1").fetchone()[0]

        wait_for(pg_ready)
        check(
            {
                "mode": "distributed",
                "redis": {"enabled": True, "url": url},
                "persistence": {
                    "checkpointer_backend": "postgres",
                    "postgres_dsn": dsn,
                    "sqlite_path": str(path / "shared.db"),
                },
                "sandbox": {"workspace_root": str(path / "threads")},
                "mcp": {"config_path": str(path / "no-mcp.json")},
            }
        )
        with psycopg.connect(dsn) as conn:
            count = conn.execute("SELECT count(*) FROM agentflow_traces").fetchone()[0]
            if count != 4 or bus.xlen("agentflow:commands") != 4:
                raise AssertionError("Mismatch between PostgreSQL and Redis command history")
            print(
                f"PASS PostgreSQL {pg} and Redis 7: {count} commands and traces",
                flush=True,
            )
    print("Removed isolated containers, network and temporary workspace.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", choices=["15", "16"], default="16")
    parser.add_argument("--service", choices=["engine", "gateway"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.service:
        service(args.service)
    else:
        main(args.postgres)
