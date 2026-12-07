import asyncio
import sys
from collections.abc import Coroutine
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from near_zero_agent.browser.controller import open_page
from near_zero_agent.browser.inspector import inspect_page
from near_zero_agent.config.settings import settings
from near_zero_agent.engine.learn import learn
from near_zero_agent.engine.replay import replay
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.observability.run_logger import RunLogger

app = typer.Typer(help="Near-Zero Web Agent")
console = Console()


@app.command()
def inspect(url: str) -> None:
    """Open a URL in an isolated browser and save a structured page snapshot."""
    asyncio.run(_inspect(url))


@app.command("learn")
def learn_application(
    url: str,
    profile: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    job_context: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
) -> None:
    """Learn an application using a local test profile."""
    logger = RunLogger(settings.log_directory, mode="learn")
    _run(learn(url, profile, logger, job_context_path=job_context), logger, "Learning")


@app.command("baseline")
def baseline_application(
    url: str,
    profile: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    job_context: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
) -> None:
    """Ask the model for each field decision without workflow or answer reuse."""
    logger = RunLogger(settings.log_directory, mode="baseline")
    _run(
        learn(url, profile, logger, baseline=True, job_context_path=job_context), logger, "Baseline"
    )


@app.command("replay")
def replay_application(
    url: str,
    profile: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    workflow_id: Annotated[str | None, typer.Option()] = None,
    job_context: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
) -> None:
    """Reuse a verified SQLite workflow in an isolated browser."""
    logger = RunLogger(settings.log_directory, mode="replay")
    _run(replay(url, profile, workflow_id, logger, job_context_path=job_context), logger, "Replay")


def _run(operation: Coroutine, logger: RunLogger, label: str) -> None:
    try:
        result = asyncio.run(operation)
    except Exception as exc:  # noqa: BLE001 - CLI boundary for browser and API failures
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        console.print(f"{label} stopped: {reason}", markup=False)
        console.print(f"Run log: {logger.path}", markup=False)
        raise typer.Exit(1) from None
    console.print(result)
    console.print(f"Run log: {logger.path}")
    if result.get("outcome") == "incomplete":
        raise typer.Exit(1)


async def _inspect(url: str) -> None:
    logger = RunLogger(settings.log_directory)
    store = WorkflowStore(settings.database_path)
    await store.initialize()
    logger.write("navigation_started", {"url": url})
    try:
        async with open_page(headless=settings.headless) as page:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(1200)
            snapshot = await inspect_page(page)
            snapshot_id = await store.save_snapshot(snapshot)
            output_dir = Path("data/snapshots")
            output_dir.mkdir(parents=True, exist_ok=True)
            output_path = output_dir / f"snapshot-{snapshot_id}.json"
            output_path.write_text(snapshot.model_dump_json(indent=2), encoding="utf-8")
            logger.write(
                "inspection_completed",
                {
                    "url": url,
                    "http_status": response.status if response else None,
                    "title": snapshot.title,
                    "field_count": len(snapshot.fields),
                    "snapshot_path": str(output_path),
                },
            )
            table = Table(title="Page inspection")
            table.add_column("Field label")
            table.add_column("Type")
            table.add_column("Required")
            for field in snapshot.fields:
                table.add_row(field.label or "(unlabelled)", field.input_type, str(field.required))
            console.print(table)
            console.print(f"Saved snapshot: {output_path}")
            console.print(f"Run log: {logger.path}")
    except Exception as exc:
        logger.write("inspection_failed", {"url": url, "error": repr(exc)})
        raise


def cli() -> None:
    if len(sys.argv) > 1 and sys.argv[1].startswith(("http://", "https://")):
        sys.argv.insert(1, "inspect")
    app()


if __name__ == "__main__":
    cli()
