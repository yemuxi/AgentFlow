# Reproduce the experiments

Use Python 3.11+ from the repository root after installing `python -m pip install -e "./backend[dev]"`. A full Git history is needed for the pinned retrieval corpus. For a shallow clone, fetch the missing commit before running the retrieval benchmark.

```bash
python -m pytest evals -q
python -m evals --smoke
python -m evals --task test-data-01
python -m evals --category collaboration --strategy adaptive
python -m evals --export evals/reports/mock
python -m evals.retrieval.benchmark --fresh --output .agentflow/retrieval.json
python scripts/showcase.py
```

## What is measured

[contracts-v1](dataset.py) contains five development contracts and 150 held-out task specifications across retrieval, calculation, tool use, collaboration and exceptions. Inspect the [fixtures](fixtures/) and [tests](test_benchmark.py). Some tasks test the same tool on different data, and some pair a request for clarification with a completed exchange. These are engineering tests, not an independent sample of user traffic. Do not tune on this published set and then report it as a fresh holdout.

Each strategy gets an isolated EngineRuntime, SQLite database and workspace. Each case receives a new thread, the same fixtures and the same profile. The adapter restricts tools and disables network search, MCP, memory and compression. The actual engine, middleware, checkpoints, worker pool and event bus execute the request. The reference is only used by the scorer or as the user's scripted clarification. Execution order rotates. Latency runs from submission through the terminal event, including scripted resumes and excluding the subsequent snapshot read and scoring. This run uses one deterministic Mock pass per strategy. For timing ranges use `--repeat 3` and a separate export directory. Small strata and P99 are noisy.

| Strategy | Intervention |
|---|---|
| single | No delegation. Explicit commands still use their tools. |
| fixed | Request a batch for eligible work even for simple commands. Clarifications and failed prerequisites may bypass dispatch. |
| adaptive | Rule-based dispatch with the same role permissions as fixed for the same task type. |
| verified | Adaptive with bounded read-only recovery and format repair. |

All arms run structural checks. Only verified can repair. Compare [raw records](reports/mock/results.json), [metrics](reports/mock/summary.json) and [report](reports/mock/report.md). The single arm cannot pass a mandatory two-worker contract. Removing that gate leaves the first three arms tied on answer correctness. The fixed and adaptive arms tied on success, with fewer tool calls but a higher P95 for adaptive. Eight recoveries concern malformed paths or fenced JSON. The remaining 80 misses in verified include 40 missing required tools, 24 incorrect answers and 16 partial results. None of the 12 natural-language citation contracts passed with Mock. The worker stubs do not understand arbitrary source questions. Prefer explicit /deep and /kb to inspect real evidence. This benchmark does not establish an LLM quality or billing improvement.

## Scoring and denominators

- [Scorer](score.py) checks decimal equality, JSON equality, listings, exact file or artifact results, required terms, workflow events, intentional rejection, clarification and loop-breaking behavior. Success requires the answer rule, required tool subset, applicable worker and citation gates, and acceptable terminal state. A correct refusal can be partial. Missing required tools take precedence over an incorrect answer in the failure histogram. Error rate is one minus success. Timeouts use all cases as denominator.
- Answer correctness omits execution gates. Exact tool accuracy compares sets. Required coverage counts tasks containing all required tools. Tool execution rate pools non-error tool ends over all observed ends, including intentional failures. Citation accuracy is exact link match only on labeled tasks. Latencies use arithmetic mean and nearest-rank percentiles. Counts and usage are per-case means. Missing usage is unknown. Costs, if available, are estimates using the configured model price.
- Correction pairs task and repetition. Recovery divides fixes by initially failed cases. Regressions divide new failures by previously successful cases. Reported overhead is the mean paired difference across all pairs, including untouched ones.
- The [retrieval benchmark](retrieval/benchmark.py) loads AgentFlow at commit [3bb413e](https://github.com/yemuxi/AgentFlow/commit/3bb413eca7acf971216fdf82bea9044321f0f9fd) via local Git objects. Its 20 source-location queries each label one declaration. Recall@5 is the proportion with a matching file and target line in the top five. Precision divides hits by five per query. Reciprocal rank and log-discounted gain are zero on a miss. Citation validity checks actual line bounds independently of relevance. [Results](retrieval/results.json) describe BM25, corpus-local LSA, RRF and lexical coverage reranking. The best recall differs by a single query. The reranker hurt recall on this corpus and is opt-in. This is a development comparison, not statistical proof of generalization.

## Resume, inspect, or change models

Each task is atomically saved under ignored `evals/runs/<fingerprint>`. Repeat the same command to reuse completed rows. The fingerprint includes tasks, fixtures, runtime code, settings and dependency metadata. Public exports omit answer and artifact bodies. Use a different export path for a new run to preserve the reference. Rebuild the static charts with `python scripts/showcase.py` after exporting.

```bash
python -m evals.review evals/runs/<fingerprint> --size 10
python -m evals.review evals/runs/<fingerprint> --judge openai --allow-real
python -m evals --profile openai --allow-real --repeat 3 --export .agentflow/real
```

Replace the fingerprint with the directory printed by the runner. The first command creates a seeded blind sample for human review under review/human. Award one point each for coverage, evidence and lack of invented claims. Mapping files stay private. Optional independent judge scores stay separate from deterministic scores. The judge must differ from the evaluated model. The last two examples require explicit authorization and an environment key such as OPENAI_API_KEY. They send benchmark content to the provider and may cost money. **REAL_MODEL and model-judge experiments are pending.** No provider costs are inferred from Mock results.
