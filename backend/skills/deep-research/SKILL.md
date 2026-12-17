---
name: deep-research
description: Structured multi-source investigation methodology with task decomposition, parallel subagent delegation, source cross-verification, and artifact synthesis.
version: 1.0.0
tags:
  - research
  - multi-agent
  - analysis
  - synthesis
enabled: true
---

# Deep Research Skill Workflow

Follow this disciplined multi-stage workflow whenever conducting architectural research, technology comparisons, market investigations, or literature syntheses.

## Stage 1: Clarify & Plan
1. Identify the core research question, comparison dimensions, target audience, and deliverable format.
2. If critical constraints (scope, priority, target platform) are ambiguous, call `ask_clarification` before spending tool budget.
3. Call `update_plan` with 3-5 concrete, verifiable milestones and update step statuses as work progresses.

## Stage 2: Parallel Evidence Gathering
1. Decompose independent investigation tracks (e.g., architecture design vs. quantitative benchmarks vs. ecosystem trade-offs).
2. Prefer parallel subagent delegation (`dispatch_subagents`) when 2+ independent angles exist:
   - Assign `researcher` subagents for web search, primary documentation inspection, and qualitative synthesis.
   - Assign `analyst` subagents for structured metric comparison, calculations, and table generation.
3. Cross-check claims across at least two independent sources; distinguish verified facts from assumptions or estimates.

## Stage 3: Synthesis & Artifact Delivery
1. Organize findings with clear headings, comparison matrices, explicit trade-offs, and actionable recommendations.
2. Persist the complete Markdown report under `/mnt/outputs/` (for example, `/mnt/outputs/research_report.md`) using `write_file` so the user can preview and download it directly.
3. In the final chat response, present a concise executive summary and reference the saved `/mnt/outputs/...` artifact path.

## Quality Checklist
- Every quantitative figure states its unit, baseline, or source context.
- Pros, cons, and operational failure modes are covered candidly.
- No fabricated URLs, benchmarks, or citations.
