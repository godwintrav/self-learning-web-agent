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
from near_zero_agent.browser.sessions import login, session_state
from near_zero_agent.config.settings import settings
from near_zero_agent.engine.learn import learn
from near_zero_agent.engine.manual_answers import CHOICES, parse_manual_answer
from near_zero_agent.engine.replay import replay
from near_zero_agent.memory.profiles import ProfileStore
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.field_semantics import is_terms_agreement
from near_zero_agent.models.page import FormField
from near_zero_agent.observability.run_logger import RunLogger

app = typer.Typer(help="Near-Zero Web Agent")
console = Console()


@app.command()
def inspect(url: str) -> None:
    """Open a URL in an isolated browser and save a structured page snapshot."""
    asyncio.run(_inspect(url))


@app.command("import-profile")
def import_profile(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    profile_id: Annotated[str, typer.Option(help="ID to use with --profile.")],
) -> None:
    """Import a profile and its legacy answer cache into SQLite."""

    async def import_file() -> None:
        store = ProfileStore(settings.database_path)
        await store.initialize()
        await store.import_file(path, profile_id)

    try:
        asyncio.run(import_file())
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Imported profile {profile_id}.")


InteractiveOption = Annotated[
    bool, typer.Option(help="Ask for missing answers and enable visible browser handoffs.")
]


SessionOption = Annotated[
    str | None, typer.Option(help="Use a named, locally saved browser sign-in.")
]


@app.command("login")
def login_browser(
    url: str,
    session: Annotated[str, typer.Option(help="Local browser session name.")] = "default",
) -> None:
    """Open dedicated Chromium for manual sign-in and save the browser session."""
    if not sys.stdin.isatty():
        raise typer.BadParameter("Login requires a terminal.")
    typer.echo("Sign in manually in the Chromium window. Keep it open until the session is saved.")
    try:
        saved = asyncio.run(
            login(url, session, lambda: typer.confirm("Save this browser session", default=False))
        )
    except typer.Abort:
        saved = False
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - CLI boundary for browser startup and shutdown
        typer.echo(f"Could not save the browser session ({type(exc).__name__}).", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Saved browser session {session!r}." if saved else "Session was not saved.")


def _selected_session(session: str | None) -> Path | None:
    if session is None:
        return None
    try:
        return session_state(session)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--session") from exc


@app.command("apply")
def apply_application(
    url: str,
    profile: Annotated[str, typer.Option(help="Profile ID or path to a JSON profile.")],
    job_context: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
    interactive: InteractiveOption = False,
    session: SessionOption = None,
) -> None:
    """Replay, transfer, or learn a job application and stop before Submit."""
    if interactive and not sys.stdin.isatty():
        raise typer.BadParameter("--interactive requires a terminal.")
    logger = RunLogger(settings.log_directory, mode="apply")
    storage_state = _selected_session(session)
    _run(
        replay(
            url,
            profile,
            None,
            logger,
            job_context_path=job_context,
            auto_learn=True,
            answer_prompt=_prompt_for_answer if interactive else None,
            browser_handoff=_prompt_for_browser_handoff if interactive else None,
            storage_state=storage_state,
        ),
        logger,
        "Apply",
    )


@app.command("learn")
def learn_application(
    url: str,
    profile: Annotated[str, typer.Option(help="Profile ID or path to a JSON profile.")],
    job_context: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
    interactive: InteractiveOption = False,
    session: SessionOption = None,
) -> None:
    """Learn an application using a local test profile."""
    logger = RunLogger(settings.log_directory, mode="learn")
    if interactive and not sys.stdin.isatty():
        raise typer.BadParameter("--interactive requires a terminal.")
    storage_state = _selected_session(session)
    _run(
        learn(
            url,
            profile,
            logger,
            job_context_path=job_context,
            answer_prompt=_prompt_for_answer if interactive else None,
            browser_handoff=_prompt_for_browser_handoff if interactive else None,
            storage_state=storage_state,
        ),
        logger,
        "Learning",
    )


def _prompt_for_browser_handoff(reason: str) -> bool:
    if reason == "linkedin_application":
        typer.echo("In Chromium, open the application form and leave it visible.")
    elif reason == "workday_application_method":
        typer.echo("In Chromium, choose a Workday application method, such as Apply Manually.")
        typer.echo("Return here once the application form or an account screen is visible.")
    elif reason == "cookie_banner":
        typer.echo("In Chromium, dismiss the cookie banner.")
    else:
        typer.echo("In Chromium, complete the site's security check if available.")
    typer.echo("Keep working in the same tab and leave final Submit untouched.")
    try:
        return typer.confirm("Continue from the current page", default=False)
    except (EOFError, typer.Abort):
        return False


def _prompt_for_answer(field: FormField) -> str | bool | None:
    try:
        typer.echo(f"\nRequired answer needed\n{field.label or field.name or 'Unnamed control'}")
        if is_terms_agreement(field):
            typer.echo("Review the terms in Chromium before answering.")
        kind = field.input_type
        instruction = {
            "checkbox": "Enter yes or no",
            "file": "Enter the local file path",
            "number": "Enter a number in the unit shown above",
        }.get(kind, "Enter your answer")
        if kind in CHOICES or kind == "checkbox_group":
            instruction = (
                "Enter option numbers separated by commas"
                if kind == "checkbox_group"
                else "Enter the option number or its exact text"
            )
            for number, choice in enumerate(field.options, 1):
                typer.echo(f"  {number}. {choice}")
        while True:
            raw = typer.prompt(f"{instruction} (Enter to skip)", default="", show_default=False)
            if not raw.strip():
                return None
            answer = parse_manual_answer(field, raw)
            if answer is not None:
                break
            typer.echo("That answer does not match the field. Try again or press Enter to skip.")
        display = ("Yes" if answer else "No") if isinstance(answer, bool) else answer
        typer.echo(f"\nAnswer to fill and save privately\n{display}\n")
        return answer if typer.confirm("Use this answer", default=False) else None
    except (EOFError, typer.Abort):
        return None


@app.command("baseline")
def baseline_application(
    url: str,
    profile: Annotated[str, typer.Option(help="Profile ID or path to a JSON profile.")],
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
    profile: Annotated[str, typer.Option(help="Profile ID or path to a JSON profile.")],
    repair: Annotated[
        bool,
        typer.Option(
            "--repair/--no-repair",
            help="Automatically repair the active workflow when the form changes.",
        ),
    ] = True,
    transfer_from: Annotated[
        str | None, typer.Option(help="Seed this form from a verified workflow on a similar form.")
    ] = None,
    workflow_id: Annotated[str | None, typer.Option()] = None,
    job_context: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
    interactive: InteractiveOption = False,
    session: SessionOption = None,
) -> None:
    """Reuse a verified SQLite workflow in an isolated browser."""
    if interactive and not sys.stdin.isatty():
        raise typer.BadParameter("--interactive requires a terminal.")
    answer_prompt = _prompt_for_answer if interactive else None
    browser_handoff = _prompt_for_browser_handoff if interactive else None
    storage_state = _selected_session(session)
    if transfer_from:
        if workflow_id:
            raise typer.BadParameter("Choose either --transfer-from or --workflow-id.")
        logger = RunLogger(settings.log_directory, mode="transfer")
        _run(
            learn(
                url,
                profile,
                logger,
                transfer_from=transfer_from,
                job_context_path=job_context,
                answer_prompt=answer_prompt,
                browser_handoff=browser_handoff,
                storage_state=storage_state,
            ),
            logger,
            "Transfer",
        )
        return
    logger = RunLogger(settings.log_directory, mode="replay")
    _run(
        replay(
            url,
            profile,
            workflow_id,
            logger,
            job_context_path=job_context,
            auto_repair=repair,
            answer_prompt=answer_prompt,
            browser_handoff=browser_handoff,
            storage_state=storage_state,
        ),
        logger,
        "Replay",
    )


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
