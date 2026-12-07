import hashlib
import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from near_zero_agent.models.workflow import WorkflowTemplate


def platform_hosts(host: str) -> tuple[str, ...]:
    for hosts in (
        ("boards.greenhouse.io", "job-boards.greenhouse.io"),
        ("jobs.lever.co", "jobs.eu.lever.co"),
    ):
        if host in hosts:
            return hosts
    return (host,)


def application_key(url: str) -> str:
    parts = urlsplit(url)
    tracking = {"gh_src", "gclid", "fbclid", "li_fat_id"}
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() not in tracking and not key.casefold().startswith("utm_")
    )
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/") or "/",
            urlencode(query),
            "",
        )
    )


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def workflow_fingerprints(workflow: WorkflowTemplate) -> tuple[str, str]:
    steps = [step.model_dump() for step in workflow.steps]
    fields = []
    for step in steps:
        field = step["metadata"]["field"]
        field["options"] = sorted(set(field["options"]))
        fields.append((field["label"], field["input_type"], field["required"]))
    instructions = [workflow.platform, workflow.page_type, workflow.version, steps]
    layout: object = sorted(fields, key=repr)
    if workflow.transitions:
        instructions.append([transition.model_dump() for transition in workflow.transitions])
        layout = (
            [
                (transition.after_step, transition.next_signature)
                for transition in workflow.transitions
            ],
            fields,
        )
    return _digest(instructions), _digest(layout)
