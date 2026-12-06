import re
import unicodedata
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from near_zero_agent.browser.form import (
    field_locator,
    fill_and_verify,
    is_identifiable,
    read_options,
)
from near_zero_agent.config.settings import settings
from near_zero_agent.engine.application import (
    FormPage,
    advance_form,
    application_page,
    current_form_page,
    load_profile,
    verify_pre_submit,
)
from near_zero_agent.engine.generated_answers import job_context, resolve_generated_answers
from near_zero_agent.engine.profile_answers import allows_direct_answer, direct_answer, draft_answer
from near_zero_agent.memory.private_answers import PrivateAnswerCache
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.page import FormField, LocatorCandidate
from near_zero_agent.models.workflow import FieldMapping, WorkflowStep
from near_zero_agent.observability.run_logger import RunLogger


def normalize(text: str | None) -> str:
    value = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(re.findall(r"\w+", value))


def match_field(saved: FormField, live: dict[int, FormField]) -> int | None:
    label = normalize(saved.label)
    candidates = {
        index: field
        for index, field in live.items()
        if field.input_type == saved.input_type
        and normalize(field.label) == label
        and (label or any(locator in saved.locators for locator in field.locators))
    }
    if len(candidates) == 1:
        return next(iter(candidates))
    located = [
        index
        for index, field in candidates.items()
        if any(
            locator.strategy in {"css", "test_id"} and locator in saved.locators
            for locator in field.locators
        )
    ]
    return located[0] if len(located) == 1 else None


async def replay(url: str, profile_path: Path, workflow_id: str | None, logger: RunLogger) -> dict:
    """Reuse a workflow and resolve any private answers missing from this profile cache."""
    started = monotonic()
    metrics = {
        "workflow_id": workflow_id,
        "ai_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "usage_status": "no_model_calls",
        "pricing_status": "no_model_calls",
        "cost_usd": 0.0,
        "correct_fields": 0,
        "expected_fields": 0,
        "actions": 0,
        "pages": 0,
    }
    outcome = "paused"
    try:
        profile = load_profile(profile_path)
        store = WorkflowStore(settings.database_path)
        await store.initialize()
        if workflow_id is None:
            winner = await store.load_winner(url)
            if winner is None:
                raise ValueError("No active workflow for this form. Run learn first.")
            workflow_id, attempt_id = winner
            metrics["workflow_id"] = workflow_id
            logger.write(
                "workflow_selected", {"workflow_id": workflow_id, "attempt_id": attempt_id}
            )
        workflow = await store.load_workflow(workflow_id)
        if workflow is None or not workflow.success_count or not workflow.steps:
            raise ValueError("No verified workflow found for that ID.")
        metrics["expected_fields"] = len(workflow.steps)
        transitions = workflow.transitions
        boundaries = [transition.after_step for transition in transitions]
        if boundaries != sorted(boundaries) or any(end > len(workflow.steps) for end in boundaries):
            raise ValueError("The saved page boundaries are invalid.")
        if len(transitions) + 1 > settings.max_application_pages:
            raise ValueError("The saved workflow exceeds the configured page limit.")

        cache = PrivateAnswerCache(profile_path, profile)
        async with application_page(url) as page:
            if urlsplit(page.url).hostname != workflow.platform:
                raise ValueError("The application host differs from the saved workflow.")

            current = await current_form_page(page)
            start = 0
            for page_number, end in enumerate([*boundaries, len(workflow.steps)], 1):
                metrics["pages"] = page_number
                logger.write("page_started", {"page": page_number, "control": current.kind})
                transition = (
                    transitions[page_number - 1] if page_number <= len(transitions) else None
                )
                if transition is None and current.kind != "submit":
                    raise ValueError("Replay found an extra page where it expected final Submit.")
                if transition is not None and (
                    current.kind != "next" or current.label != transition.control
                ):
                    raise ValueError(
                        "The saved intermediate control did not match the application."
                    )
                incomplete = await _replay_page(
                    page,
                    current,
                    workflow.steps[start:end],
                    url,
                    profile_path,
                    profile,
                    cache,
                    logger,
                    metrics,
                )
                if incomplete:
                    outcome = "incomplete"
                    break
                if transition is None:
                    await verify_pre_submit(page, current)
                    outcome = "verified_pre_submit"
                    break
                metrics["actions"] += 1
                logger.write(
                    "transition_attempted", {"page": page_number, "control": current.label}
                )
                current = await advance_form(page, current)
                if current.signature != transition.next_signature:
                    raise ValueError(
                        "Replay reached a page that differs from the saved transition."
                    )
                logger.write(
                    "transition_verified", {"page": page_number, "next_page": page_number + 1}
                )
                start = end
    except (PlaywrightError, ValueError) as exc:
        logger.write(
            "replay_paused",
            {
                "reason": str(exc) if type(exc) is ValueError else type(exc).__name__,
            },
        )
        raise
    finally:
        metrics["elapsed_seconds"] = round(monotonic() - started, 3)
        metrics["outcome"] = outcome
        logger.write("replay_completed", metrics)
    return metrics


async def _replay_page(
    page: Page,
    current: FormPage,
    steps: list[WorkflowStep],
    url: str,
    profile_path: Path,
    profile: dict[str, str | bool],
    cache: PrivateAnswerCache,
    logger: RunLogger,
    metrics: dict,
) -> bool:
    live = current.fields
    matches = {}
    private_fields = {}
    for number, step in enumerate(steps):
        saved = FormField.model_validate(step.metadata.get("field", {}))
        primary = LocatorCandidate(strategy=step.locator_strategy, value=step.locator_value)
        if primary not in saved.locators:
            saved.locators.append(primary)
        index = match_field(saved, live)
        key = step.semantic_field
        source_keys = step.metadata.get("draft_source_keys", [])
        private_answer = step.metadata.get("uses_private_answer", False)
        if (
            index is None
            or index in matches
            or (key not in profile and not source_keys and not private_answer)
        ):
            logger.write("step_unmatched", {"step": number, "profile_key": key})
            raise ValueError(
                f"Saved step {number + 1} could not be matched to a field and profile key."
            )

        field = live[index]
        if private_answer:
            answer = None
        elif source_keys:
            try:
                answer = draft_answer(field, source_keys, profile)
            except ValueError:
                logger.write(
                    "step_unmatched",
                    {
                        "step": number,
                        "draft_source_keys": source_keys,
                    },
                )
                raise ValueError(
                    f"Saved draft for step {number + 1} needs profile facts."
                ) from None
        else:
            if not allows_direct_answer(field, key):
                logger.write("step_unmatched", {"step": number, "profile_key": key})
                raise ValueError(
                    f"Saved step {number + 1} needs an explicit matching profile answer."
                )
            answer = direct_answer(field, key, profile)
        control = field_locator(page, field)
        if not await is_identifiable(page, field):
            logger.write("step_unmatched", {"step": number, "profile_key": key})
            raise ValueError(f"Saved step {number + 1} matched an ambiguous control.")
        options = await read_options(page, field, control)
        if saved.options and {normalize(option) for option in options} != {
            normalize(option) for option in saved.options
        }:
            logger.write(
                "step_unmatched",
                {
                    "step": number,
                    "profile_key": key,
                    "reason": "options_changed",
                },
            )
            raise ValueError(f"Options changed for saved step {number + 1}.")

        if private_answer:
            field.options = options
            private_fields[index] = field
        matches[index] = (
            step.action,
            answer,
            FieldMapping(
                field_id=index,
                profile_key=key,
                draft_source_keys=source_keys,
                true_option=step.metadata.get("true_option"),
                false_option=step.metadata.get("false_option"),
            ),
        )

    generated = (
        await resolve_generated_answers(
            private_fields, profile, cache, await job_context(page, url), logger, metrics
        )
        if private_fields
        else {}
    )
    unresolved = private_fields.keys() - generated.keys()
    missing = [index for index, field in live.items() if field.required and index not in matches]
    if missing:
        logger.write("fields_unmatched", {"field_ids": missing})
        metrics["expected_fields"] += len(missing)
    if missing or unresolved:
        metrics["unanswered_fields"] = [
            live[index].label or str(index) for index in sorted(set(missing) | unresolved)
        ]

    for index, (action, answer, mapping) in matches.items():
        if index in unresolved:
            continue
        private_answer = generated.get(index)
        if private_answer is not None:
            answer = private_answer.value
        metrics["actions"] += 1
        try:
            verified = await fill_and_verify(
                page,
                live[index],
                mapping,
                answer,
                profile_path.parent,
            )
        except (PlaywrightError, ValueError) as exc:
            logger.write(
                "step_failed",
                {
                    "field_id": index,
                    "action": action,
                    "profile_key": mapping.profile_key,
                    "error_type": type(exc).__name__,
                },
            )
            raise ValueError(f"Could not execute the saved mapping for field {index}.") from exc
        logger.write(
            "field_verified",
            {
                "field_id": index,
                "action": action,
                "profile_key": mapping.profile_key,
                "passed": verified,
                "draft_source_keys": mapping.draft_source_keys,
            },
        )
        if not verified:
            raise ValueError(f"Verification failed for saved field {index}.")
        metrics["correct_fields"] += 1
        if private_answer is not None and private_answer.source_keys:
            await cache.save(
                private_answer.cache_key,
                live[index].label or "",
                private_answer.value,
                private_answer.source_keys,
            )

    return bool(missing or unresolved)
