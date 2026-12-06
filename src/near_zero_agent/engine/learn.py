from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from near_zero_agent.browser.form import (
    field_locator,
    fill_and_verify,
    is_identifiable,
    read_options,
)
from near_zero_agent.config.settings import settings
from near_zero_agent.engine.application import (
    application_fields,
    application_page,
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
from near_zero_agent.models.workflow import FieldMapping, WorkflowStep, WorkflowTemplate
from near_zero_agent.observability.run_logger import RunLogger


async def learn(url: str, profile_path: Path, logger: RunLogger) -> dict:
    """Learn and store a verified single-page flow with an identifiable final control."""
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
    }
    outcome = "failed"
    workflow = None
    store = WorkflowStore(settings.database_path)
    await store.initialize()
    try:
        profile = load_profile(profile_path)
        async with application_page(url) as (page, submit):
            fields = await application_fields(page)
            required = {index for index, field in fields.items() if field.required}
            metrics["expected_fields"] = len(required)
            if not required:
                raise ValueError("No required application fields were identified.")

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
                        answers[index] = draft_answer(
                            fields[index], mapping.draft_source_keys, profile
                        )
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
            cache = PrivateAnswerCache(profile_path, profile)
            unresolved = {
                index: fields[index] for index in sorted(required - mappings.keys() - ambiguous)
            }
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
            metrics["expected_fields"] = len(required | mappings.keys())
            missing = required - mappings.keys()
            unanswered = [fields[index].label or str(index) for index in sorted(missing)]
            file_fields = {index for index, field in fields.items() if field.input_type == "file"}
            if (
                file_fields
                and "resume_path" in profile
                and not any(
                    mappings[index].profile_key == "resume_path"
                    for index in file_fields & mappings.keys()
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
                verified = await fill_and_verify(
                    page, field, mapping, answers[index], profile_path.parent
                )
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

            if unanswered:
                metrics["unanswered_fields"] = unanswered
                outcome = "incomplete"
            else:
                await verify_pre_submit(page, submit)
                workflow = WorkflowTemplate(
                    workflow_id=logger.run_id,
                    platform=urlsplit(page.url).hostname or "unknown",
                    page_type="application",
                    steps=steps,
                    success_count=1,
                )
                outcome = "verified_pre_submit"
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
