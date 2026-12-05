import json
import re
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.async_api import Route

from near_zero_agent.browser.controller import open_page
from near_zero_agent.browser.form import field_locator, fill_and_verify, read_options
from near_zero_agent.browser.inspector import inspect_page
from near_zero_agent.config.settings import settings
from near_zero_agent.llm.learning import plan_fields
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.workflow import WorkflowStep, WorkflowTemplate
from near_zero_agent.observability.run_logger import RunLogger


async def _read_only(route: Route) -> None:
    if route.request.method in {"GET", "HEAD", "OPTIONS"}:
        await route.continue_()
    else:
        await route.abort()


async def learn(url: str, profile_path: Path, logger: RunLogger) -> dict:
    """Learn and store a verified single-page flow with an identifiable final control."""
    started = monotonic()
    metrics = {
        "ai_calls": 0,
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
        "correct_fields": 0,
        "expected_fields": 0,
        "workflow_id": None,
    }
    outcome = "failed"
    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        if not isinstance(profile, dict) or any(
            not isinstance(value, (str, bool)) for value in profile.values()
        ):
            raise ValueError("Use a JSON object of string and boolean profile values.")

        async with open_page(headless=settings.headless) as page:
            await page.route("**/*", _read_only)
            response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if response is None or not response.ok:
                raise ValueError("The application page could not be opened.")
            submit = page.get_by_role(
                "button", name=re.compile(r"^(submit application|submit)$", re.IGNORECASE)
            )
            await submit.wait_for(timeout=10000)
            page.set_default_timeout(10000)
            snapshot = await inspect_page(page)
            fields = {
                index: field
                for index, field in enumerate(snapshot.fields)
                if field.locators
                and (field.required or field.input_type == "file")
                and not (field.input_type == "text" and not field.label)
            }
            required = {index for index, field in fields.items() if field.required}
            metrics["expected_fields"] = len(required)
            if not required:
                raise ValueError("No required application fields were identified.")

            observations = []
            for index, field in fields.items():
                control = field_locator(page, field)
                if await control.count() != 1:
                    raise ValueError(f"Field {index} is not uniquely identifiable.")
                observations.append(
                    {
                        "field_id": index,
                        "label": field.label or field.name,
                        "type": field.input_type,
                        "required": field.required,
                        "options": await read_options(page, field, control),
                    }
                )

            plan = await plan_fields(
                observations,
                {key: type(value).__name__ for key, value in profile.items()},
                logger,
                metrics,
            )
            mappings = {mapping.field_id: mapping for mapping in plan.mappings}
            logger.write(
                "field_plan",
                {
                    "mappings": [
                        {"field_id": index, "profile_key": mapping.profile_key}
                        for index, mapping in mappings.items()
                    ]
                },
            )
            if (
                len(mappings) != len(plan.mappings)
                or not mappings.keys() <= fields.keys()
                or any(mapping.profile_key not in profile for mapping in mappings.values())
            ):
                raise ValueError("The model returned invalid or duplicate mappings.")
            metrics["expected_fields"] = len(required | mappings.keys())
            if any(field.input_type == "file" for field in fields.values()) and (
                "resume_path" in profile
                and not any(
                    fields[index].input_type == "file" and mapping.profile_key == "resume_path"
                    for index, mapping in mappings.items()
                )
            ):
                raise ValueError("The résumé upload needs a verified mapping.")
            missing = required - mappings.keys()
            if missing:
                labels = ", ".join(fields[index].label or str(index) for index in sorted(missing))
                raise ValueError(f"Required fields need a verified mapping: {labels}")

            steps = []
            for index in sorted(fields, key=lambda index: fields[index].input_type == "file"):
                field = fields[index]
                if index not in mappings:
                    continue
                mapping = mappings[index]
                verified = await fill_and_verify(
                    page, field, mapping, profile[mapping.profile_key], profile_path.parent
                )
                logger.write(
                    "field_verified",
                    {
                        "field_id": index,
                        "profile_key": mapping.profile_key,
                        "passed": verified,
                    },
                )
                if not verified:
                    raise ValueError(f"Verification failed for {field.label or field.name}.")
                metrics["correct_fields"] += 1
                candidate = field.locators[0]
                actions = {
                    "checkbox": "check",
                    "file": "upload",
                    "combobox": "select",
                    "select": "select",
                }
                steps.append(
                    WorkflowStep(
                        action=actions.get(field.input_type, "fill"),
                        semantic_field=mapping.profile_key,
                        locator_strategy=candidate.strategy,
                        locator_value=candidate.value,
                        required=field.required,
                        metadata={
                            "field": field.model_dump(),
                            "true_option": mapping.true_option,
                            "false_option": mapping.false_option,
                        },
                    )
                )

            if not await submit.is_visible() or await page.locator("form :invalid").count():
                raise ValueError("The application did not pass the pre-submit check.")
            workflow = WorkflowTemplate(
                workflow_id=logger.run_id,
                platform=urlsplit(page.url).hostname or "unknown",
                page_type="application",
                steps=steps,
                success_count=1,
            )
            store = WorkflowStore(settings.database_path)
            await store.initialize()
            await store.save_workflow(workflow)
            metrics["workflow_id"] = workflow.workflow_id
            outcome = "verified_pre_submit"
    finally:
        metrics["elapsed_seconds"] = round(monotonic() - started, 3)
        logger.write("learning_completed", {"outcome": outcome, **metrics})
    return metrics
