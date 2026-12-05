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

## Learn a single-page application

```bash
HEADLESS=true uv run nzwa learn 'https://job-boards.greenhouse.io/greenhouse/jobs/8214721' \
  --profile data/profiles/avery.json
```

Use a local JSON test profile and configure OpenAI in `.env`. The command maps
fields from the live form, verifies values against the browser, and saves the
workflow to SQLite when it reaches the final submit control. Browser write
requests are blocked during this dry run. A résumé check confirms selection
in the browser. The run summary and JSONL log report field checks and model
usage.

## Replay a saved workflow

Replay uses the active winner for the application URL. Pass `--workflow-id`
to reproduce a specific earlier run.

```bash
HEADLESS=true uv run nzwa replay 'https://job-boards.greenhouse.io/greenhouse/jobs/8214721' \
  --profile data/profiles/avery.json
```

SQLite keeps one reusable workflow per exact instruction fingerprint and
one attempt record per learning run. It ranks verified attempts for the
active form layout by fewer actions, lower known cost, and shorter time,
with attempt registration order as the final tie-breaker. URL lookup
ignores recognized tracking parameters and retains job identifiers.

Replay checks the live controls before filling. If a required field is
added, replay pauses and logs the unmatched field. Run `learn` again with
the corresponding answer in the profile. A verified run on the changed
layout can activate a new workflow revision for the same URL. Earlier
workflows and attempt records remain available. Final Submit is the
stopping point in both modes.

## Safety boundary

The agent can inspect and dry-run a single-page application. Later application workflows will fill test/application data but must pause for explicit human review before final submission. Legal declarations and other sensitive attestations must come from verified user-provided data; the agent must not guess.

## Evidence discipline

Each experiment should produce an immutable run record with timestamps, model/provider, input/output tokens, estimated or reported cost, actions, outcome, and artifact paths. Do not fabricate metrics: report only measured results.
