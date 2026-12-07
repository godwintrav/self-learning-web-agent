import json
import re
from pathlib import Path

from near_zero_agent.models.page import FormField

CHOICES = {"radio_group", "select", "combobox"}
TEXT = {"text", "textarea", "email", "tel", "url", "search"}
SUPPORTED = CHOICES | TEXT | {"checkbox", "checkbox_group", "number", "file"}


def valid_manual_answer(field: FormField, answer: str | bool | None) -> bool:
    if field.input_type == "checkbox":
        return isinstance(answer, bool)
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 3000:
        return False
    if field.input_type == "checkbox_group":
        try:
            options = json.loads(answer)
        except ValueError:
            return False
        return (
            isinstance(options, list)
            and bool(options)
            and all(
                isinstance(option, str)
                and field.options.count(option) == 1
                and options.count(option) == 1
                for option in options
            )
        )
    if field.input_type in CHOICES:
        return field.options.count(answer) == 1
    if field.input_type == "number":
        return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", answer))
    if field.input_type == "file":
        return Path(answer).is_absolute() and Path(answer).is_file()
    return field.input_type in TEXT


def parse_manual_answer(field: FormField, text: str) -> str | bool | None:
    value = text.strip()
    if not value:
        return None
    if field.input_type == "checkbox_group":
        numbers = [part.strip() for part in value.split(",")]
        if any(
            not part.isdecimal() or not 1 <= int(part) <= len(field.options) for part in numbers
        ):
            return None
        value = json.dumps([field.options[int(part) - 1] for part in numbers])
    if (
        field.input_type in CHOICES
        and value.isdecimal()
        and int(value) in range(1, len(field.options) + 1)
    ):
        return field.options[int(value) - 1]
    if field.input_type == "checkbox":
        return {"yes": True, "no": False, "y": True, "n": False}.get(value.casefold())
    if field.input_type == "file":
        path = Path(value).expanduser().resolve()
        value = str(path)
    return value if valid_manual_answer(field, value) else None
