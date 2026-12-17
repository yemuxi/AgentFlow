---
name: data-analysis
description: Reproducible exploratory data analysis workflow inside the isolated sandbox covering schema inspection, statistical validation, script generation, and deliverable export.
version: 1.0.0
tags:
  - data
  - statistics
  - python
  - sandbox
enabled: true
---

# Data Analysis Skill Workflow

Use this workflow when analyzing uploaded datasets, CSV/JSON logs, experimental metrics, or quantitative tables.

## Stage 1: Workspace & Schema Discovery
1. Call `list_dir` on `/mnt/uploads` and `/mnt/workspace` to discover available input files.
2. Inspect file headers, row counts, data types, missing values, and encoding before running aggregations.
3. Call `update_plan` outlining inspection, cleaning, computation, and deliverable generation steps.

## Stage 2: Reproducible Sandbox Execution
1. Write clean, self-contained Python scripts under `/mnt/workspace/` (e.g., `/mnt/workspace/analyze.py`) rather than fragile one-liners.
2. Run scripts via `execute_command` and verify `exit_code == 0`.
3. Compute robust descriptive statistics:
   - Sample size (`count`), missing/null rate, and duplicate count.
   - Central tendency (`mean`, `median`) and dispersion (`stdev`, `min`, `max`, quantiles).
   - Outlier detection and segment-level breakdowns where relevant.
4. When quick numeric summaries are needed, you may also invoke the `mcp__agentflow-demo__calculate_stats` tool if connected.

## Stage 3: Verification & Artifact Export
1. Double-check totals, percentages (summing to 100% where expected), and units.
2. Save cleaned datasets, summary JSON/CSV files, or Markdown analysis reports into `/mnt/outputs/`.
3. Summarize key insights, anomalies, data caveats, and recommended next actions clearly for the user.
