# Near-Zero Web Agent

A Python browser agent that learns application-form workflows once, reuses them deterministically on similar forms, and invokes an LLM only for genuinely unfamiliar fields or recovery.

## Current milestone

**Milestone 0: project foundation and browser inspection.** The current CLI can open a URL in a dedicated Playwright browser, inspect visible form controls, and save a structured page snapshot. It does not submit applications.

## Architecture

- `browser/`: Playwright lifecycle and DOM inspection.
- `models/`: validated page, field, and workflow schemas.
- `memory/`: SQLite persistence for reusable workflow knowledge.
- `engine/`: field classification and deterministic execution (next milestones).
- `llm/`: provider abstraction for OpenAI and Ollama (next milestones).
- `observability/`: append-only JSONL run events and token/cost accounting.

## Setup

```bash
uv sync --extra dev
uv run playwright install chromium
cp .env.example .env
```

Set `OPENAI_API_KEY` if using OpenAI. For Ollama, start the Ollama service and pull the model configured in `.env`.

## Inspect a page

```bash
uv run nzwa inspect https://example.com
```

The browser runs in its own Playwright-managed Chromium instance. Use only test accounts and test data.

## Safety boundary

The initial implementation is inspection-only. Later application workflows will fill test/application data but must pause for explicit human review before final submission. Legal declarations and other sensitive attestations must come from verified user-provided data; the agent must not guess.

## Evidence discipline

Each experiment should produce an immutable run record with timestamps, model/provider, input/output tokens, estimated or reported cost, actions, outcome, and artifact paths. Do not fabricate metrics: report only measured results.
