from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from near_zero_agent.engine import learn as learning
from near_zero_agent.engine.application import FormPage
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.form_identity import application_key
from near_zero_agent.models.page import FormField
from near_zero_agent.models.workflow import WorkflowStep, WorkflowTemplate
from near_zero_agent.observability.run_logger import RunLogger

URL = "https://job-boards.greenhouse.io/example/jobs/12"


def workflow(workflow_id: str, label: str = "First name") -> WorkflowTemplate:
    field = FormField(label=label, input_type="text", required=True)
    return WorkflowTemplate(
        workflow_id=workflow_id,
        platform="job-boards.greenhouse.io",
        page_type="application",
        success_count=1,
        steps=[
            WorkflowStep(
                action="fill",
                semantic_field="first_name",
                locator_strategy="css",
                locator_value="#name",
                required=True,
                metadata={"field": field.model_dump()},
            )
        ],
    )


async def record(
    store: WorkflowStore,
    candidate: WorkflowTemplate,
    *,
    actions: int = 2,
    cost: float | None = 0.01,
    seconds: float = 2,
    outcome: str = "verified_pre_submit",
) -> str | None:
    return await store.record_attempt(
        url=URL,
        attempt_id=candidate.workflow_id,
        outcome=outcome,
        actions=actions,
        cost_usd=cost,
        elapsed_seconds=seconds,
        log_path=Path("fixture.jsonl"),
        workflow=candidate,
    )


def test_application_key_ignores_tracking_and_retains_job_identity() -> None:
    assert (
        application_key(
            "https://EXAMPLE.test/application/?utm_source=linkedin&token=12&gh_src=abc#apply"
        )
        == "https://example.test/application?token=12"
    )
    assert application_key(URL) != application_key(URL.replace("/12", "/13"))


async def test_winner_ranking_and_equivalent_workflow_deduplication(tmp_path: Path) -> None:
    store = WorkflowStore(tmp_path / "agent.db")
    await store.initialize()
    assert await record(store, workflow("initial"), actions=3, cost=0) == "initial"
    assert await record(store, workflow("unknown"), cost=None, seconds=1) == "initial"
    assert await record(store, workflow("known"), seconds=10) == "initial"
    assert await store.load_winner(URL) == ("initial", "known")
    assert await record(store, workflow("fast")) == "initial"
    assert await record(store, workflow("tie")) == "initial"
    assert await store.load_winner(URL + "?gh_src=tracking") == ("initial", "fast")
    assert await store.load_workflow("tie") is None
    winners = await store.load_platform_winners("boards.greenhouse.io")
    assert [item.workflow_id for item in winners] == ["initial"]
    assert await store.load_platform_winners("jobs.lever.co") == []


async def test_only_verified_repair_replaces_winner(tmp_path: Path) -> None:
    store = WorkflowStore(tmp_path / "agent.db")
    await store.initialize()
    await record(store, workflow("original"))
    assert (
        await record(store, workflow("failed", "Given name"), outcome="incomplete", actions=0)
        is None
    )
    assert await store.load_workflow("failed") is None
    assert await store.load_winner(URL) == ("original", "original")
    assert await record(store, workflow("repair", "Given name"), cost=0.20) == "repair"
    assert await store.load_winner(URL) == ("repair", "repair")
    assert await store.load_workflow("original") is not None


async def test_automatic_transfer_prefers_more_required_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = WorkflowStore(tmp_path / "agent.db")
    await store.initialize()
    first = workflow("partial")
    full = workflow("full")
    email = FormField(label="Email", input_type="email", required=True)
    full.steps.append(
        WorkflowStep(
            action="fill",
            semantic_field="email",
            locator_strategy="css",
            locator_value="#email",
            required=True,
            metadata={"field": email.model_dump()},
        )
    )
    for path, candidate in ((URL, first), (URL.replace("/12", "/13"), full)):
        await store.record_attempt(
            url=path,
            attempt_id=candidate.workflow_id,
            workflow=candidate,
            outcome="verified_pre_submit",
            actions=len(candidate.steps),
            cost_usd=0,
            elapsed_seconds=1,
            log_path=tmp_path / "fixture.jsonl",
        )

    monkeypatch.setattr(learning, "is_identifiable", AsyncMock(return_value=True))
    monkeypatch.setattr(learning, "field_locator", Mock())
    monkeypatch.setattr(learning, "read_options", AsyncMock(return_value=[]))
    form = FormPage(
        Mock(),
        "submit",
        "Submit",
        "/jobs/14",
        (),
        {
            1: FormField(label="First name", input_type="text", required=True),
            2: email,
        },
    )
    selected = await learning._select_transfer_source(
        Mock(),
        form,
        "boards.greenhouse.io",
        store,
        {"first_name": "Avery", "email": "avery@example.com"},
        RunLogger(tmp_path),
    )
    assert selected is not None and selected.workflow_id == "full"
