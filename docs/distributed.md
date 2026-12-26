# Distributed smoke test

Run this from the repository root with Python 3.11+ in the project environment and Docker configured for local Linux containers. The script needs the PostgreSQL extra. No API key or external model is used.

```sh
python -m pip install -e "./backend[postgres]"
docker pull redis:7-alpine
docker pull postgres:16-alpine
python scripts/distributed_smoke.py
```

For a second compatibility check, pull `postgres:15-alpine` and run `python scripts/distributed_smoke.py --postgres 15`. The script uses locally available images only. It creates a unique Docker network and two disposable containers published to random loopback ports, generates a temporary database password and shares one temporary workspace between the gateway and engine. It stops only the containers it created. No existing Compose project, database or volume is reused.

## Checks

1. Validate `docker-compose.yml` on its own and with `docker-compose.sandbox.yml`.
2. Start the FastAPI application with its distributed worker disabled. Start an independent `EngineRuntime` process. Both use Redis Streams, PostgreSQL, the local sandbox and the built-in Mock model.
3. Upload a document through the gateway. Execute arithmetic and check the persisted answer, replayable SSE terminal event and trace.
4. Interrupt a knowledge query for clarification, restart both Python processes, recover the pending checkpoint and answer the question. Verify that the engine can retrieve the uploaded text, that the trace contains a search span and that the text stays out of the trace.
5. Exercise agent dispatch and scope history and knowledge queries to another owner. Compare Redis command count with PostgreSQL trace count.

A failure raises an exception and returns a nonzero status. The test exercises actual database servers and two native Python processes. It does not build the application images, launch Nginx, grant Docker socket access, or measure model quality or cluster throughput. On Windows it runs the processes on a selector event loop for psycopg compatibility.

## Deployment notes

For the complete application stack, inspect the [Compose file](../docker-compose.yml), then use `docker compose up --build` on a trusted development host. Compose uses fixed service names. Set `AGENTFLOW_HTTP_PORT` to select a free port. Keep the application behind authenticated access controls. Owner identifiers scope the queries and provide no authentication. The example credentials are for local development only.

The gateway and engine need the same PostgreSQL DSN, Redis command namespace and workspace mount. PostgreSQL stores checkpoints, thread metadata, memories and traces. The knowledge index uses a separate SQLite file alongside the configured SQLite path on the shared local volume. Deploy the pair on one host with coherent file locking. Multi-host volume semantics, crash recovery of in-flight Redis commands and concurrent replicas executing the same thread are outside this test. Startup in this test is sequential to initialize the database schema before opening the worker.
