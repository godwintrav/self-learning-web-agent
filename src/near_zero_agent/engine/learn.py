import re
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from openai import OpenAIError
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
    open_question_topic,
    prompt_required_answer,
    remember_verified,
    resolve_generated_answers,
)
from near_zero_agent.engine.job_context import job_context, load_job_context
from near_zero_agent.engine.manual_answers import CHOICES, SUPPORTED
from near_zero_agent.engine.profile_answers import (
    DEMOGRAPHIC_CONSENT_KEY,
    ROUTINE_PRIVACY_APPROVAL_KEY,
    allows_direct_answer,
    can_draft,
    direct_answer,
    draft_answer,
    is_future_opportunities_retention,
    profile_mapping,
    story_intent,
)
from near_zero_agent.engine.replay import match_field, normalize
from near_zero_agent.llm.learning import plan_fields
from near_zero_agent.memory.private_answers import PrivateAnswerCache
from near_zero_agent.memory.profiles import ProfileStore
from near_zero_agent.memory.store import WorkflowStore
from near_zero_agent.models.field_semantics import is_terms_agreement
from near_zero_agent.models.form_identity import platform_hosts
from near_zero_agent.models.page import FormField
from near_zero_agent.models.workflow import (
    FieldMapping,
    LearningPlan,
    PageTransition,
    WorkflowStep,
    WorkflowTemplate,
)
from near_zero_agent.observability.run_logger import RunLogger


async def learn(
    url: str,
    profile_path: str | Path,
    logger: RunLogger,
    *,
    baseline: bool = False,
    repair: bool = False,
    transfer_from: str | None = None,
    auto_transfer: bool = False,
    allow_new_workflow: bool = False,
    opened_application: tuple[Page, str, dict[str, str]] | None = None,
    replay_metrics: dict | None = None,
    job_context_path: Path | None = None,
    answer_prompt: AnswerPrompt | None = None,
    browser_handoff: BrowserHandoff | None = None,
    storage_state: Path | None = None,
) -> dict:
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
    if replay_metrics is not None:
        started -= replay_metrics["elapsed_seconds"]
        for key in (
            "ai_calls",
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "usage_status",
            "pricing_status",
            "cost_usd",
        ):
            metrics[key] = replay_metrics[key]
        if repair:
            metrics["replay_actions_before_repair"] = replay_metrics["actions"]
    outcome = "failed"
    workflow = None
    application_url = url
    store = None if baseline else WorkflowStore(settings.database_path)
    if store is not None:
        await store.initialize()
    try:
        profiles = ProfileStore(settings.database_path)
        await profiles.initialize()
        profile_id, profile_path, profile = await profiles.resolve(profile_path)
        supplied_context = load_job_context(job_context_path)
        cache = (
            None if baseline else PrivateAnswerCache(settings.database_path, profile_id, profile)
        )
        browser = (
            nullcontext(opened_application)
            if opened_application is not None
            else open_job_application(
                url,
                logger,
                lookup_overview=not supplied_context,
                handoff=browser_handoff,
                storage_state=storage_state,
            )
        )
        async with (
            browser as (
                page,
                application_url,
                posting_context,
            )
        ):
            supplied_context = {**posting_context, **supplied_context}
            current = await current_form_page(page, logger, browser_handoff)
            platform = urlsplit(page.url).hostname or "unknown"
            saved = None
            if auto_transfer:
                saved = await _select_transfer_source(
                    page, current, platform, store, profile, logger
                )
                if saved is not None:
                    transfer_from = saved.workflow_id
                elif allow_new_workflow:
                    logger.write("learning_new_form", {"reason": "no_compatible_workflow"})
                else:
                    raise ValueError("No compatible saved workflow for this form. Run learn first.")
            if repair or transfer_from:
                source_id = transfer_from
                if source_id is None:
                    winner = await store.load_winner(application_url)
                    if winner is None:
                        raise ValueError("No active workflow to repair. Run learn first.")
                    source_id = winner[0]
                if saved is None:
                    saved = await store.load_workflow(source_id)
                if not saved or not saved.success_count or not saved.steps:
                    raise ValueError("No verified workflow found for that ID.")
                compatible_hosts = platform_hosts(platform) if transfer_from else (platform,)
                if saved.platform not in compatible_hosts:
                    raise ValueError("The saved workflow does not match this application host.")
                logger.write(
                    "transfer_started" if transfer_from else "repair_started",
                    {"source_workflow_id": saved.workflow_id},
                )
                metrics["source_workflow_id"] = saved.workflow_id
                boundaries = [0, *(step.after_step for step in saved.transitions), len(saved.steps)]
            steps = []
            transitions = []
            seen = {current.signature}
            for page_number in range(1, settings.max_application_pages + 1):
                metrics["pages"] = page_number
                logger.write("page_started", {"page": page_number, "control": current.kind})
                saved_steps = (
                    saved.steps[boundaries[page_number - 1] : boundaries[page_number]]
                    if saved is not None and page_number < len(boundaries)
                    else []
                )
                page_steps, unanswered = await _learn_page(
                    page,
                    current,
                    application_url,
                    profile_path,
                    profile,
                    cache,
                    logger,
                    metrics,
                    baseline=baseline,
                    supplied_context=supplied_context,
                    answer_prompt=answer_prompt,
                    saved_steps=saved_steps,
                    transfer=transfer_from is not None,
                )
                steps.extend(page_steps)
                observed = {field_identity(field) for field in current.fields.values()}
                revealed = {
                    index: field
                    for index, field in (await application_fields(page)).items()
                    if field.required and field_identity(field) not in observed
                }
                if revealed:
                    logger.write(
                        "required_fields_revealed", {"page": page_number, "count": len(revealed)}
                    )
                    late_steps, late_unanswered = await _learn_page(
                        page,
                        replace(current, fields=revealed),
                        application_url,
                        profile_path,
                        profile,
                        cache,
                        logger,
                        metrics,
                        baseline=baseline,
                        supplied_context=supplied_context,
                        answer_prompt=answer_prompt,
                    )
                    for step in late_steps:
                        step.metadata["revealed_after_fill"] = True
                    steps.extend(late_steps)
                    unanswered.extend(late_unanswered)
                    current = replace(current, fields={**current.fields, **revealed})
                if unanswered:
                    metrics["unanswered_fields"] = unanswered
                    outcome = "incomplete"
                    break
                if current.kind == "submit":
                    invalid_fields = await verify_pre_submit(page, current)
                    if invalid_fields:
                        observed_labels = {
                            field.label or field.name for field in current.fields.values()
                        }
                        metrics["expected_fields"] += len(set(invalid_fields) - observed_labels)
                        metrics["unanswered_fields"] = invalid_fields
                        logger.write("pre_submit_invalid", {"fields": invalid_fields})
                        outcome = "incomplete"
                        break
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
                following = await advance_form(page, current, logger, browser_handoff)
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
            "baseline_stopped" if baseline else "learning_stopped",
            {
                "page": metrics["pages"],
                "reason": str(exc) if type(exc) is ValueError else type(exc).__name__,
            },
        )
        raise
    finally:
        metrics["elapsed_seconds"] = round(monotonic() - started, 3)
        if metrics["ai_calls"] == 0:
            metrics.update(
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                cost_usd=0.0,
                usage_status="no_model_calls",
                pricing_status="no_model_calls",
            )
        if store is not None:
            metrics["workflow_id"] = await store.record_attempt(
                url=application_url,
                attempt_id=logger.run_id,
                outcome=outcome,
                actions=metrics["actions"],
                cost_usd=metrics["cost_usd"],
                elapsed_seconds=metrics["elapsed_seconds"],
                log_path=logger.path,
                workflow=workflow,
            )
        metrics["outcome"] = outcome
        logger.write("baseline_completed" if baseline else "learning_completed", metrics)
    return metrics


def _reuse_mappings(
    saved_steps: tuple[WorkflowStep, ...] | list[WorkflowStep],
    fields: dict[int, FormField],
    profile: dict[str, str | bool],
    *,
    transfer: bool,
) -> dict[int, FieldMapping]:
    reused = {}
    for step in saved_steps:
        if step.metadata.get("uses_private_answer") or step.metadata.get("revealed_after_fill"):
            continue
        if transfer and step.metadata.get("draft_source_keys"):
            continue
        if not step.semantic_field and not step.metadata.get("draft_source_keys"):
            continue
        saved_field = FormField.model_validate(step.metadata["field"])
        if transfer and not normalize(saved_field.label):
            continue
        index = match_field(
            saved_field,
            fields,
            profile_link=transfer and step.semantic_field in {"github_url", "linkedin_url"},
        )
        if index is None or index in reused:
            continue
        field = fields[index]
        key = step.semantic_field
        if key and (key not in profile or not allows_direct_answer(field, key)):
            continue
        if {normalize(option) for option in saved_field.options} != {
            normalize(option) for option in field.options
        }:
            # Older workflows can omit the dynamic country dropdown's options.
            country = profile.get("country")
            if not (
                transfer
                and key == "country"
                and normalize(field.label) == "country"
                and field.input_type == "combobox"
                and not saved_field.options
                and isinstance(country, str)
                and country.strip()
                and sum(
                    bool(re.fullmatch(re.escape(country) + r"(?: +\+\d+)?", option, re.IGNORECASE))
                    for option in field.options
                )
                == 1
            ):
                continue
        reused[index] = FieldMapping(
            field_id=index,
            profile_key=key,
            true_option=step.metadata.get("true_option"),
            false_option=step.metadata.get("false_option"),
            draft_source_keys=step.metadata.get("draft_source_keys", []),
        )
    return reused


async def _select_transfer_source(
    page: Page,
    current: FormPage,
    host: str,
    store: WorkflowStore,
    profile: dict[str, str | bool],
    logger: RunLogger,
) -> WorkflowTemplate | None:
    candidates = await store.load_platform_winners(host)
    fields = {}
    if candidates:
        for index, field in current.fields.items():
            if await is_identifiable(page, field):
                field.options = await read_options(page, field, field_locator(page, field))
                fields[index] = field

    best = None
    best_score = (0, 0, 0)
    for workflow in candidates:
        if not workflow.success_count or not workflow.steps:
            continue
        first_page = (
            workflow.steps[: workflow.transitions[0].after_step]
            if workflow.transitions
            else workflow.steps
        )
        matches = _reuse_mappings(first_page, fields, profile, transfer=True)
        required_matches = sum(fields[index].required for index in matches)
        if not required_matches:
            continue
        score = (required_matches, len(matches), -(len(first_page) - len(matches)))
        logger.write(
            "transfer_candidate_scored",
            {
                "workflow_id": workflow.workflow_id,
                "required_matches": required_matches,
                "matched_fields": len(matches),
                "unmatched_source_fields": -score[2],
            },
        )
        if score > best_score:
            best = workflow
            best_score = score

    if best is not None:
        logger.write("transfer_source_selected", {"workflow_id": best.workflow_id})
    return best


async def _learn_page(
    page: Page,
    current: FormPage,
    url: str,
    profile_path: Path,
    profile: dict[str, str | bool],
    cache: PrivateAnswerCache | None,
    logger: RunLogger,
    metrics: dict,
    *,
    baseline: bool,
    supplied_context: dict[str, str],
    answer_prompt: AnswerPrompt | None,
    saved_steps: tuple[WorkflowStep, ...] | list[WorkflowStep] = (),
    transfer: bool = False,
) -> tuple[list[WorkflowStep], list[str]]:
    fields = current.fields
    required = {index for index, field in fields.items() if field.required}
    observations = []
    ambiguous = set()
    for index, field in fields.items():
        if (
            baseline
            and not field.required
            and not re.search(
                r"\b(resume|résumé|cv)\b", f"{field.label or ''} {field.name or ''}", re.IGNORECASE
            )
        ):
            continue
        control = field_locator(page, field)
        if not await is_identifiable(page, field):
            ambiguous.add(index)
            logger.write("field_unmatched", {"field_id": index, "reason": "locator"})
            continue
        field.options = await read_options(page, field, control)
        explicit = profile_mapping(index, field, profile)
        if not baseline and (is_future_opportunities_retention(field) or is_terms_agreement(field)):
            continue
        if (
            not baseline
            and explicit is not None
            and explicit.profile_key in {DEMOGRAPHIC_CONSENT_KEY, ROUTINE_PRIVACY_APPROVAL_KEY}
        ):
            continue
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

    reused = _reuse_mappings(
        saved_steps,
        {index: field for index, field in fields.items() if index not in ambiguous},
        profile,
        transfer=transfer,
    )
    if saved_steps:
        logger.write(
            "transfer_field_scope" if transfer else "repair_field_scope",
            {
                "reused_field_ids": sorted(reused),
                "unmatched_field_ids": sorted(required - reused.keys()),
                "reused_mappings": [
                    {"label": fields[index].label, "profile_key": mapping.profile_key}
                    for index, mapping in sorted(reused.items())
                ],
            },
        )
        observations = [item for item in observations if item["field_id"] not in reused]

    context = None
    portable = {
        index: field
        for index, field in fields.items()
        if index in required
        and index not in ambiguous
        and (
            open_question_topic(field)
            or story_intent(field)
            or (cache is not None and cache.path.is_file())
        )
    }
    generated = {}
    if cache is not None and portable:
        context = await job_context(page, url, supplied_context)
        generated = await resolve_generated_answers(
            portable, profile, cache, context, logger, metrics, generate=False
        )
        observations = [item for item in observations if item["field_id"] not in generated]

    if not baseline:
        observations = [
            item for item in observations if story_intent(fields[item["field_id"]]) is None
        ]
    if transfer:
        logger.write("transfer_model_scope", {"fields": observations})
    schema = {key: type(value).__name__ for key, value in profile.items()}
    if baseline:
        plan = LearningPlan(mappings=[])
        for observation in observations:
            index = observation["field_id"]
            logger.write(
                "field_decision_started", {"field_id": index, "label": observation["label"]}
            )
            decision = await plan_fields([observation], schema, logger, metrics)
            if any(mapping.field_id != index for mapping in decision.mappings):
                logger.write("mappings_rejected", {"field_ids": [index], "reason": "field_scope"})
                continue
            plan.mappings.extend(decision.mappings)
    else:
        plan = LearningPlan(mappings=[])
        if observations:
            try:
                plan = await plan_fields(observations, schema, logger, metrics)
            except (OpenAIError, ValueError) as exc:
                if answer_prompt is None:
                    raise
                logger.write("field_planning_unavailable", {"error_type": type(exc).__name__})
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
    mappings.update(reused)
    for index, field in fields.items():
        if index in ambiguous or index in reused:
            continue
        mapping = profile_mapping(index, field, profile)
        if mapping is not None:
            mappings[index] = mapping
        elif is_future_opportunities_retention(field):
            mappings.pop(index, None)
    answers = {}
    rejected = []
    for index, mapping in mappings.items():
        key = mapping.profile_key
        if index in ambiguous or story_intent(fields[index]) is not None:
            rejected.append(index)
        elif key is None and mapping.draft_source_keys:
            if open_question_topic(fields[index]) is not None:
                rejected.append(index)
                continue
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
    unresolved = {
        index: fields[index]
        for index in sorted(required - mappings.keys() - ambiguous - generated.keys())
    }
    if unresolved:
        context = context or await job_context(page, url, supplied_context)
        batches = (
            ({index: field} for index, field in unresolved.items()) if baseline else [unresolved]
        )
        for batch in batches:
            generated.update(
                await resolve_generated_answers(batch, profile, cache, context, logger, metrics)
            )
    for index, answer in generated.items():
        answers[index] = answer.value
        mappings[index] = FieldMapping(
            field_id=index,
            profile_key="resume_path" if fields[index].input_type == "file" else None,
            true_option=None,
            false_option=None,
        )
    metrics["expected_fields"] += len(required | mappings.keys())
    missing = required - mappings.keys()
    pending_stories = {
        index for index in missing - ambiguous if story_intent(fields[index]) is not None
    }
    if pending_stories:
        logger.write("story_input_needed", {"field_ids": sorted(pending_stories)})
    can_prompt = (
        {index for index in required - ambiguous if fields[index].input_type in SUPPORTED}
        if answer_prompt is not None and cache is not None
        else set()
    )
    prompted = missing & can_prompt
    if can_prompt and context is None:
        context = await job_context(page, url, supplied_context)
    unanswered = [fields[index].label or str(index) for index in sorted(missing - prompted)]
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
    ordered_fields = sorted(mappings, key=lambda index: (fields[index].input_type == "file", index))
    queue = [*ordered_fields, *sorted(prompted)]
    prompted_once = set()
    for index in queue:
        field = fields[index]
        label = field.label or field.name or str(index)
        if index in prompted:
            prompted_once.add(index)
            if field.input_type in CHOICES and not field.options:
                field.options = await read_options(page, field, field_locator(page, field))
                if not field.options:
                    unanswered.append(label)
                    continue
            confirmed = await prompt_required_answer(
                index, field, answer_prompt, cache, context, logger
            )
            if confirmed is None:
                unanswered.append(label)
                continue
            generated[index] = confirmed
            answers[index] = confirmed.value
            mappings[index] = FieldMapping(
                field_id=index,
                profile_key="resume_path" if field.input_type == "file" else None,
                true_option=None,
                false_option=None,
            )
        mapping = mappings[index]
        actions = {
            "checkbox": "check",
            "checkbox_group": "check",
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
        try:
            verified = await fill_and_verify(
                page, field, mapping, answers[index], profile_path.parent
            )
        except (PlaywrightError, ValueError) as exc:
            logger.write(
                "field_action_failed",
                {
                    "field_id": index,
                    "error_type": type(exc).__name__,
                },
            )
            verified = False
        logger.write(
            "field_verified",
            {
                "field_id": index,
                "action": action,
                "profile_key": mapping.profile_key,
                "passed": verified,
                "label": field.label,
                "locator": field.locators[0].value,
            },
        )
        if not verified:
            if index in can_prompt and index not in prompted_once:
                prompted.add(index)
                queue.append(index)
            else:
                unanswered.append(label)
            continue
        metrics["correct_fields"] += 1
        private_answer = generated.get(index)
        if cache is not None and private_answer is not None:
            await remember_verified(cache, field, private_answer)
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
