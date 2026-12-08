# Repository Guidelines

## Project Structure

The Python package lives in `src/near_zero_agent/`. The Typer CLI starts in `main.py`. Put Playwright lifecycle and form inspection code in `browser/`, Pydantic schemas in `models/`, SQLite persistence in `memory/`, settings in `config/`, and JSONL run logging in `observability/`. The `engine/` and `llm/` packages are placeholders for future workflow execution and provider integration. Inspection writes snapshots under `data/snapshots/`. Keep test fixtures with the tests that use them.

## Development Commands

- `uv sync --extra dev` installs the project and development dependencies. Use Python 3.11 or newer.
- `uv run playwright install chromium` installs the browser used by the CLI.
- `uv run nzwa https://example.com` opens the URL in Chromium and saves a structured page snapshot. The current single-command CLI takes the URL directly.
- `uv run pytest` runs the test suite. `uv run ruff check .` lints the repository.
- `uv build` builds the wheel and source distribution with Hatchling.

## Coding Style

Use four-space indentation, `snake_case` for modules, functions, and variables, and `PascalCase` for classes. Add type hints to new public interfaces. Ruff targets Python 3.11 with a 100-character line length.

## Testing

Use pytest and pytest-asyncio. Async tests are discovered automatically through the configured auto mode. Place tests under `tests/` and use names such as `test_inspector.py` and `test_extracts_required_fields`. Use controlled HTML fixtures for browser tests and temporary databases for persistence tests. Unit tests under `tests/unit/` run without a live browser or model API. The repository has no configured coverage threshold.

## Commits and Pull Requests

Git history contains one commit (`first commit`). Use a brief, descriptive subject, such as `Handle unlabeled form fields`. In the PR, summarize the change, link the related issue if one exists, and report the checks you ran. For inspection changes, include a sanitized snapshot if it helps reviewers verify the result.

## Local Configuration

Use `.env.example` as the template for local settings. Keep credentials in the ignored `.env` file and use test data for browser inspection.
