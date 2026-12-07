import re
import unicodedata
from dataclasses import replace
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
    BrowserHandoff,
    FormPage,
    advance_form,
    application_fields,
    current_form_page,
    field_identity,
    open_job_application,
    verify_pre_submit,
)
from near_zero_agent.engine.generated_answers import (
    AnswerPrompt,
    prompt_required_answer,
    remember_verified,
    resolve_generated_answers,
)
from near_zero_agent.engine.job_context import job_context, load_job_context
from near_zero_agent.engine.profile_answers import (
    PRIVACY_CERTIFICATION_KEY,
    ROUTINE_PRIVACY_APPROVAL_KEY,
    allows_direct_answer,
    direct_answer,
    draft_answer,
)
from near_zero_agent.memory.private_answers import PrivateAnswerCache
from near_zero_agent.memory.profiles import ProfileStore
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.page import FormField, LocatorCandidate
from near_zero_agent.models.workflow import FieldMapping, WorkflowStep
from near_zero_agent.observability.run_logger import RunLogger


def normalize(text: str | None) -> str:
    value = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(re.findall(r"\w+", value))


def _profile_link_label(label: str) -> str:
    matched = re.fullmatch(r"(github|linkedin)(?: profile)?(?: (?:url|link))?", label)
    return matched[1] if matched else label


def match_field(
    saved: FormField, live: dict[int, FormField], *, profile_link: bool = False
) -> int | None:
    label = normalize(saved.label)
    if profile_link:
        label = _profile_link_label(label)
    candidates = {
        index: field
        for index, field in live.items()
        if field.input_type == saved.input_type
        and (
            _profile_link_label(normalize(field.label)) if profile_link else normalize(field.label)
        )
        == label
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


class FormDrift(ValueError):
    """The live form differs from the verified workflow."""

    metrics: dict


async def replay(
    url: str,
    profile_path: str | Path,
    workflow_id: str | None,
    logger: RunLogger,
    *,
    job_context_path: Path | None = None,
    auto_repair: bool = True,
    auto_learn: bool = False,
    answer_prompt: AnswerPrompt | None = None,
    browser_handoff: BrowserHandoff | None = None,
    storage_state: Path | None = None,
) -> dict:
    try:
        return await _replay_saved(
            url,
            profile_path,
            workflow_id,
            logger,
            job_context_path=job_context_path,
            auto_learn=auto_learn,
            answer_prompt=answer_prompt,
            browser_handoff=browser_handoff,
            storage_state=storage_state,
        )
    except FormDrift as exc:
        if not auto_repair or workflow_id is not None:
            raise ValueError(str(exc)) from exc
        # Repair opens a fresh page so partial replay actions cannot affect verification.
        from near_zero_agent.engine.learn import learn

        return await learn(
            url,
            profile_path,
            logger,
            repair=True,
            job_context_path=job_context_path,
            replay_metrics=exc.metrics,
            answer_prompt=answer_prompt,
            browser_handoff=browser_handoff,
            storage_state=storage_state,
        )


async def _replay_saved(
    url: str,
    profile_path: str | Path,
    workflow_id: str | None,
    logger: RunLogger,
    *,
    job_context_path: Path | None = None,
    auto_learn: bool,
    answer_prompt: AnswerPrompt | None,
    browser_handoff: BrowserHandoff | None,
    storage_state: Path | None,
) -> dict:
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
    drift = None
    delegated = False
    try:
        profiles = ProfileStore(settings.database_path)
        await profiles.initialize()
        profile_id, profile_path, profile = await profiles.resolve(profile_path)
        supplied_context = load_job_context(job_context_path)
        store = WorkflowStore(settings.database_path)
        await store.initialize()
        cache = PrivateAnswerCache(settings.database_path, profile_id, profile)
        async with open_job_application(
            url,
            logger,
            lookup_overview=not supplied_context,
            handoff=browser_handoff,
            storage_state=storage_state,
        ) as (
            page,
            application_url,
            posting_context,
        ):
            supplied_context = {**posting_context, **supplied_context}
            if workflow_id is None:
                winner = await store.load_winner(application_url)
                if winner is None:
                    from near_zero_agent.engine.learn import learn

                    delegated = True
                    logger.write("transfer_lookup_started", {"reason": "no_active_workflow"})
                    metrics["elapsed_seconds"] = round(monotonic() - started, 3)
                    return await learn(
                        url,
                        profile_path,
                        logger,
                        auto_transfer=True,
                        allow_new_workflow=auto_learn,
                        opened_application=(page, application_url, posting_context),
                        job_context_path=job_context_path,
                        replay_metrics=metrics,
                        answer_prompt=answer_prompt,
                    )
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
            if boundaries != sorted(boundaries) or any(
                end > len(workflow.steps) for end in boundaries
            ):
                raise ValueError("The saved page boundaries are invalid.")
            if len(transitions) + 1 > settings.max_application_pages:
                raise ValueError("The saved workflow exceeds the configured page limit.")

            if urlsplit(page.url).hostname != workflow.platform:
                raise ValueError("The application host differs from the saved workflow.")

            current = await current_form_page(page, logger, browser_handoff)
            start = 0
            for page_number, end in enumerate([*boundaries, len(workflow.steps)], 1):
                metrics["pages"] = page_number
                logger.write("page_started", {"page": page_number, "control": current.kind})
                transition = (
                    transitions[page_number - 1] if page_number <= len(transitions) else None
                )
                if transition is None and current.kind != "submit":
                    raise FormDrift("Replay found an extra page where it expected final Submit.")
                if transition is not None and (
                    current.kind != "next" or current.label != transition.control
                ):
                    raise FormDrift("The saved intermediate control did not match the application.")
                page_steps = workflow.steps[start:end]
                late_steps = [
                    step for step in page_steps if step.metadata.get("revealed_after_fill")
                ]
                early_steps = [
                    step for step in page_steps if not step.metadata.get("revealed_after_fill")
                ]
                late_identities = {
                    field_identity(FormField.model_validate(step.metadata["field"]))
                    for step in late_steps
                }
                early_fields = {
                    index: field
                    for index, field in current.fields.items()
                    if field_identity(field) not in late_identities
                }
                incomplete = await _replay_page(
                    page,
                    replace(current, fields=early_fields),
                    early_steps,
                    application_url,
                    profile_path,
                    profile,
                    cache,
                    logger,
                    metrics,
                    supplied_context,
                    answer_prompt,
                )
                if late_steps and not incomplete:
                    late_fields = {
                        index: field
                        for index, field in (await application_fields(page)).items()
                        if field_identity(field) in late_identities
                    }
                    incomplete = await _replay_page(
                        page,
                        replace(current, fields=late_fields),
                        late_steps,
                        application_url,
                        profile_path,
                        profile,
                        cache,
                        logger,
                        metrics,
                        supplied_context,
                        answer_prompt,
                    )
                if incomplete:
                    outcome = "incomplete"
                    break
                known_fields = {
                    field_identity(field) for field in current.fields.values()
                } | late_identities
                if any(
                    field.required and field_identity(field) not in known_fields
                    for field in (await application_fields(page)).values()
                ):
                    raise FormDrift(
                        "Replay revealed a required field absent from the saved workflow."
                    )
                if transition is None:
                    invalid_fields = await verify_pre_submit(page, current)
                    if invalid_fields:
                        observed_labels = {
                            field.label or field.name for field in current.fields.values()
                        }
                        metrics["expected_fields"] += len(set(invalid_fields) - observed_labels)
                        metrics["unanswered_fields"] = invalid_fields
                        logger.write("pre_submit_invalid", {"fields": invalid_fields})
                        outcome = "incomplete"
                    else:
                        outcome = "verified_pre_submit"
                    break
                metrics["actions"] += 1
                logger.write(
                    "transition_attempted", {"page": page_number, "control": current.label}
                )
                current = await advance_form(page, current, logger, browser_handoff)
                if current.signature != transition.next_signature:
                    raise FormDrift("Replay reached a page that differs from the saved transition.")
                logger.write(
                    "transition_verified", {"page": page_number, "next_page": page_number + 1}
                )
                start = end
    except FormDrift as exc:
        drift = exc
        raise
    except (PlaywrightError, ValueError) as exc:
        if not delegated:
            logger.write(
                "replay_paused",
                {"reason": str(exc) if type(exc) is ValueError else type(exc).__name__},
            )
        raise
    finally:
        metrics["elapsed_seconds"] = round(monotonic() - started, 3)
        metrics["outcome"] = outcome
        if drift is not None:
            drift.metrics = metrics
            logger.write("replay_form_drift", {**metrics, "reason": str(drift)})
        elif not delegated:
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
    supplied_context: dict[str, str],
    answer_prompt: AnswerPrompt | None,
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
        if (
            index is not None
            and key == PRIVACY_CERTIFICATION_KEY
            and profile.get(ROUTINE_PRIVACY_APPROVAL_KEY) is True
            and allows_direct_answer(live[index], ROUTINE_PRIVACY_APPROVAL_KEY)
        ):
            key = ROUTINE_PRIVACY_APPROVAL_KEY
        source_keys = step.metadata.get("draft_source_keys", [])
        private_answer = step.metadata.get("uses_private_answer", False)
        if index is None or index in matches:
            logger.write("step_unmatched", {"step": number, "profile_key": key})
            raise FormDrift(f"Saved step {number + 1} could not be matched to a live field.")

        field = live[index]
        answer = None
        if not private_answer:
            if source_keys:
                try:
                    answer = draft_answer(field, source_keys, profile)
                except ValueError:
                    pass
            elif key in profile and allows_direct_answer(field, key):
                answer = direct_answer(field, key, profile)
            if answer is None:
                logger.write(
                    "saved_profile_answer_missing", {"field_id": index, "profile_key": key}
                )
        control = field_locator(page, field)
        if not await is_identifiable(page, field):
            logger.write("step_unmatched", {"step": number, "profile_key": key})
            raise FormDrift(f"Saved step {number + 1} matched an ambiguous control.")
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
            raise FormDrift(f"Options changed for saved step {number + 1}.")

        if answer is None or answer == "":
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

    missing = [index for index, field in live.items() if field.required and index not in matches]
    if missing:
        logger.write("fields_unmatched", {"field_ids": missing})
        raise FormDrift("The live form has required fields absent from the saved workflow.")

    generated = {}
    if private_fields:
        context = await job_context(page, url, supplied_context)
        generated = await resolve_generated_answers(
            private_fields, profile, cache, context, logger, metrics
        )
        if answer_prompt is not None:
            for index in sorted(private_fields.keys() - generated.keys()):
                confirmed = await prompt_required_answer(
                    index, private_fields[index], answer_prompt, cache, context, logger
                )
                if confirmed is not None:
                    generated[index] = confirmed
    unresolved = private_fields.keys() - generated.keys()
    if unresolved:
        metrics["unanswered_fields"] = [
            live[index].label or str(index) for index in sorted(unresolved)
        ]

    for index, (action, answer, mapping) in matches.items():
        if index in unresolved:
            continue
        private_answer = generated.get(index)
        if private_answer is not None:
            answer = private_answer.value
            mapping = FieldMapping(
                field_id=index,
                profile_key="resume_path" if live[index].input_type == "file" else None,
                true_option=None,
                false_option=None,
            )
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
        if private_answer is not None:
            await remember_verified(cache, live[index], private_answer)
    return bool(unresolved)
