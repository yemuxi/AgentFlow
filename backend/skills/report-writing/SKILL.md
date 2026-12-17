---
name: report-writing
description: Executive-grade technical and business report authoring specification with structured sections, evidence tables, risk analysis, and downloadable artifact formatting.
version: 1.0.0
tags:
  - writing
  - report
  - documentation
  - artifacts
enabled: true
---

# Report Writing Skill Workflow

Apply this specification when drafting formal technical design docs, executive briefings, audit summaries, or comparative reports.

## Recommended Document Structure
1. **Title & Metadata**: Clear report title, date/scope, and audience.
2. **Executive Summary**: 3-5 bullet takeaways answering the user's core question up front.
3. **Context & Objectives**: Problem statement, evaluation criteria, and scope boundaries.
4. **Detailed Findings & Comparison Matrix**:
   - Use Markdown tables for multi-option comparisons (criteria, metrics, trade-offs, verdict).
   - Keep paragraphs scannable (<= 4 sentences) and highlight key terms in bold.
5. **Risks, Limitations & Mitigations**: Explicitly note uncertainties, edge cases, and assumptions.
6. **Actionable Recommendations**: Prioritized P0 / P1 / P2 next steps with clear ownership or effort estimates.
7. **References & Artifacts**: Cite data sources, sandbox scripts, or supporting files.

## Delivery Rules
1. Write the finalized report to `/mnt/outputs/<descriptive_name>.md` via `write_file`.
2. Ensure all Markdown tables, code blocks, and headings render cleanly with balanced syntax.
3. Return a concise high-signal summary in chat alongside the artifact path rather than duplicating massive raw appendices.
