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
from near_zero_agent.engine.profile_answers import (
    allows_direct_answer,
    can_draft,
    direct_answer,
    draft_answer,
    profile_mapping,
)
from near_zero_agent.llm.learning import plan_fields
from near_zero_agent.memory.private_answers import PrivateAnswerCache
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.workflow import (
    FieldMapping,
    LearningPlan,
    PageTransition,
    WorkflowStep,
    WorkflowTemplate,
)
from near_zero_agent.observability.run_logger import RunLogger


async def learn(url: str, profile_path: Path, logger: RunLogger) -> dict:
    """Learn and store a verified application flow up to its final control."""
    started = monotonic()
    metrics = {
        "ai_calls": 0,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "usage_status": "unavailable",
        "pricing_status": "unavailable",
        "cost_usd": None,
        "correct_fields": 0,
        "expected_fields": 0,
        "workflow_id": None,
        "actions": 0,
        "pages": 0,
    }
    outcome = "failed"
    workflow = None
    store = WorkflowStore(settings.database_path)
    await store.initialize()
    try:
        profile = load_profile(profile_path)
        cache = PrivateAnswerCache(profile_path, profile)
        async with application_page(url) as page:
            current = await current_form_page(page)
            platform = urlsplit(page.url).hostname or "unknown"
            steps = []
            transitions = []
            seen = {current.signature}
            for page_number in range(1, settings.max_application_pages + 1):
                metrics["pages"] = page_number
                logger.write("page_started", {"page": page_number, "control": current.kind})
                page_steps, unanswered = await _learn_page(
                    page, current, url, profile_path, profile, cache, logger, metrics
                )
                steps.extend(page_steps)
                if unanswered:
                    metrics["unanswered_fields"] = unanswered
                    outcome = "incomplete"
                    break
                if current.kind == "submit":
                    await verify_pre_submit(page, current)
                    if not steps:
                        raise ValueError("No application fields were verified.")
                    workflow = WorkflowTemplate(
                        workflow_id=logger.run_id,
                        platform=platform,
                        page_type="application",
                        steps=steps,
                        transitions=transitions,
                        success_count=1,
                    )
                    outcome = "verified_pre_submit"
                    break
                if page_number == settings.max_application_pages:
                    raise ValueError("The application exceeded the configured page limit.")
                metrics["actions"] += 1
                logger.write(
                    "transition_attempted", {"page": page_number, "control": current.label}
                )
                following = await advance_form(page, current)
                if following.signature in seen:
                    raise ValueError("The application returned to a previously visited step.")
                transitions.append(
                    PageTransition(
                        after_step=len(steps),
                        control=current.label,
                        next_signature=following.signature,
                    )
                )
                logger.write(
                    "transition_verified", {"page": page_number, "next_page": page_number + 1}
                )
                seen.add(following.signature)
                current = following
    except (PlaywrightError, ValueError) as exc:
        logger.write(
            "learning_stopped",
            {
                "page": metrics["pages"],
                "reason": str(exc) if type(exc) is ValueError else type(exc).__name__,
            },
        )
        raise
    finally:
        metrics["elapsed_seconds"] = round(monotonic() - started, 3)
        metrics["workflow_id"] = await store.record_attempt(
            url=url,
            attempt_id=logger.run_id,
            outcome=outcome,
            actions=metrics["actions"],
            cost_usd=metrics["cost_usd"],
            elapsed_seconds=metrics["elapsed_seconds"],
            log_path=logger.path,
            workflow=workflow,
        )
        metrics["outcome"] = outcome
        logger.write("learning_completed", metrics)
    return metrics


async def _learn_page(
    page: Page,
    current: FormPage,
    url: str,
    profile_path: Path,
    profile: dict[str, str | bool],
    cache: PrivateAnswerCache,
    logger: RunLogger,
    metrics: dict,
) -> tuple[list[WorkflowStep], list[str]]:
    fields = current.fields
    required = {index for index, field in fields.items() if field.required}
    observations = []
    ambiguous = set()
    for index, field in fields.items():
        control = field_locator(page, field)
        if not await is_identifiable(page, field):
            ambiguous.add(index)
            logger.write("field_unmatched", {"field_id": index, "reason": "locator"})
            continue
        field.options = await read_options(page, field, control)
        observations.append(
            {
                "field_id": index,
                "label": field.label or field.name,
                "type": field.input_type,
                "required": field.required,
                "options": field.options,
                "allows_draft": can_draft(field),
            }
        )

    plan = (
        await plan_fields(
            observations,
            {key: type(value).__name__ for key, value in profile.items()},
            logger,
            metrics,
        )
        if observations
        else LearningPlan(mappings=[])
    )
    mappings = {mapping.field_id: mapping for mapping in plan.mappings}
    logger.write(
        "field_plan",
        {
            "mappings": [
                {
                    "field_id": index,
                    "profile_key": mapping.profile_key,
                    "draft_source_keys": mapping.draft_source_keys,
                }
                for index, mapping in mappings.items()
            ]
        },
    )
    if len(mappings) != len(plan.mappings) or not mappings.keys() <= fields.keys():
        raise ValueError("The model returned invalid or duplicate mappings.")
    for index, field in fields.items():
        if index in ambiguous:
            continue
        mapping = profile_mapping(index, field, profile)
        if mapping is not None:
            mappings[index] = mapping
    answers = {}
    rejected = []
    for index, mapping in mappings.items():
        key = mapping.profile_key
        if index in ambiguous:
            rejected.append(index)
        elif key is None and mapping.draft_source_keys:
            try:
                answers[index] = draft_answer(fields[index], mapping.draft_source_keys, profile)
            except ValueError:
                rejected.append(index)
        elif (
            key is not None
            and key in profile
            and not key.startswith("fact_")
            and not mapping.draft_source_keys
            and allows_direct_answer(fields[index], key)
        ):
            answers[index] = direct_answer(fields[index], key, profile)
        else:
            rejected.append(index)
    for index in rejected:
        del mappings[index]
    if rejected:
        logger.write("mappings_rejected", {"field_ids": rejected})
    unresolved = {index: fields[index] for index in sorted(required - mappings.keys() - ambiguous)}
    generated = (
        await resolve_generated_answers(
            unresolved, profile, cache, await job_context(page, url), logger, metrics
        )
        if unresolved
        else {}
    )
    for index, answer in generated.items():
        answers[index] = answer.value
        mappings[index] = FieldMapping(
            field_id=index, profile_key=None, true_option=None, false_option=None
        )
    metrics["expected_fields"] += len(required | mappings.keys())
    missing = required - mappings.keys()
    unanswered = [fields[index].label or str(index) for index in sorted(missing)]
    file_fields = {index for index, field in fields.items() if field.input_type == "file"}
    if (
        file_fields
        and "resume_path" in profile
        and not any(
            mappings[index].profile_key == "resume_path" for index in file_fields & mappings.keys()
        )
        and not file_fields & missing
    ):
        unanswered.append("Resume/CV")
        metrics["expected_fields"] += 1
    if unanswered:
        logger.write("fields_unanswered", {"fields": unanswered})

    steps = []
    for index in sorted(fields, key=lambda index: fields[index].input_type == "file"):
        field = fields[index]
        if index not in mappings:
            continue
        mapping = mappings[index]
        actions = {
            "checkbox": "check",
            "file": "upload",
            "combobox": "select",
            "select": "select",
            "radio_group": "select",
        }
        action = actions.get(field.input_type, "fill")
        metrics["actions"] += 1
        logger.write(
            "field_attempted",
            {
                "field_id": index,
                "action": action,
                "profile_key": mapping.profile_key,
                "draft_source_keys": mapping.draft_source_keys,
            },
        )
        verified = await fill_and_verify(page, field, mapping, answers[index], profile_path.parent)
        logger.write(
            "field_verified",
            {
                "field_id": index,
                "action": action,
                "profile_key": mapping.profile_key,
                "passed": verified,
            },
        )
        if not verified:
            unanswered.append(field.label or field.name or str(index))
            continue
        metrics["correct_fields"] += 1
        private_answer = generated.get(index)
        if private_answer is not None and private_answer.source_keys:
            await cache.save(
                private_answer.cache_key,
                field.label or "",
                private_answer.value,
                private_answer.source_keys,
            )
        candidate = field.locators[0]
        steps.append(
            WorkflowStep(
                action=action,
                semantic_field=mapping.profile_key,
                locator_strategy=candidate.strategy,
                locator_value=candidate.value,
                required=field.required,
                metadata={
                    "field": field.model_dump(),
                    "true_option": mapping.true_option,
                    "false_option": mapping.false_option,
                    **({"uses_private_answer": True} if index in generated else {}),
                    **(
                        {"draft_source_keys": mapping.draft_source_keys}
                        if mapping.draft_source_keys
                        else {}
                    ),
                },
            )
        )

    return steps, unanswered
