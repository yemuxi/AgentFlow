# MOCK · agentflow-demo-v1 · 600 runs · 2026-12-26

Dataset contracts-v1 · test · fingerprint `b1abc2e33cee8ffdcb8998c9e7f2328cdd434f5e118a4e8866f0d602b0bdb12c`

![Measured strategy comparison](comparison.svg)

Mock results measure workflow contracts only. Timings are machine specific. No cost or usage inferred from missing provider records. See [protocol](../../README.md).

| Strategy | Difficulty | Passed | Answer only | Exact tools | Required tools | Mean ms | P95 ms | Mean tools | Agents | Tokens | USD (estimated) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| single | all | 56/150 | 41.3% | 42.7% | 42.7% | 70.3 | 134.9 | 1.27 | 1.00 | Unknown | Unknown |
| single | complex | 7/62 | 11.3% | 11.3% | 11.3% | 79.2 | 139.0 | 1.77 | 1.00 | Unknown | Unknown |
| single | medium | 15/48 | 43.8% | 47.9% | 47.9% | 64.2 | 120.2 | 0.98 | 1.00 | Unknown | Unknown |
| single | simple | 34/40 | 85.0% | 85.0% | 85.0% | 63.7 | 90.1 | 0.85 | 1.00 | Unknown | Unknown |
| fixed | all | 62/150 | 41.3% | 22.7% | 66.7% | 92.9 | 162.2 | 2.62 | 2.55 | Unknown | Unknown |
| fixed | complex | 7/62 | 11.3% | 9.7% | 50.0% | 111.7 | 190.1 | 3.56 | 2.81 | Unknown | Unknown |
| fixed | medium | 21/48 | 43.8% | 37.5% | 60.4% | 82.1 | 142.7 | 2.12 | 2.25 | Unknown | Unknown |
| fixed | simple | 34/40 | 85.0% | 25.0% | 100.0% | 76.9 | 132.3 | 1.75 | 2.50 | Unknown | Unknown |
| adaptive | all | 62/150 | 41.3% | 42.7% | 62.7% | 79.1 | 174.8 | 1.67 | 1.40 | Unknown | Unknown |
| adaptive | complex | 7/62 | 11.3% | 11.3% | 50.0% | 96.7 | 193.2 | 2.55 | 1.77 | Unknown | Unknown |
| adaptive | medium | 21/48 | 43.8% | 47.9% | 60.4% | 73.7 | 130.3 | 1.23 | 1.25 | Unknown | Unknown |
| adaptive | simple | 34/40 | 85.0% | 85.0% | 85.0% | 58.3 | 76.8 | 0.85 | 1.00 | Unknown | Unknown |
| verified | all | 70/150 | 46.7% | 42.7% | 62.7% | 79.1 | 172.1 | 1.71 | 1.40 | Unknown | Unknown |
| verified | complex | 7/62 | 11.3% | 11.3% | 50.0% | 98.7 | 188.2 | 2.55 | 1.77 | Unknown | Unknown |
| verified | medium | 29/48 | 60.4% | 47.9% | 60.4% | 68.8 | 150.2 | 1.33 | 1.25 | Unknown | Unknown |
| verified | simple | 34/40 | 85.0% | 85.0% | 85.0% | 61.2 | 95.4 | 0.85 | 1.00 | Unknown | Unknown |

The collaboration subset requires two completed workers. A single agent cannot meet this process requirement. Answer only removes the worker-count and required-tool gates. A correct rejection can have a partial runtime status.

- single · collaboration answer only 20.0% vs full contract 0.0%.
- fixed · collaboration answer only 20.0% vs full contract 20.0%.
- adaptive · collaboration answer only 20.0% vs full contract 20.0%.
- verified · collaboration answer only 20.0% vs full contract 20.0%.

## Paired correction ablation

Among 150 paired runs, adaptive had 88 failed contracts. Verified attempted a correction in 8 runs. 8 failures became successes and 0 successes became failures. Mean paired latency change -0.003 ms.

## Failure counts

- single · {'missing_tool': 70, 'partial': 24}
- fixed · {'missing_tool': 40, 'partial': 24, 'answer': 24}
- adaptive · {'missing_tool': 40, 'partial': 24, 'answer': 24}
- verified · {'missing_tool': 40, 'partial': 16, 'answer': 24}

[Task records](results.json) · [CSV](results.csv) · [All metrics](summary.json)
