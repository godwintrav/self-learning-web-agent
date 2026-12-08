from unittest.mock import Mock

import pytest

from near_zero_agent.engine.generated_answers import prompt_required_answer
from near_zero_agent.engine.manual_answers import parse_manual_answer, valid_manual_answer
from near_zero_agent.engine.profile_answers import allows_direct_answer
from near_zero_agent.engine.replay import match_field
from near_zero_agent.models.page import FormField, LocatorCandidate


def test_profile_link_alias_requires_explicit_transfer_matching() -> None:
    saved = FormField(label="GitHub profile*", input_type="text")
    live = {
        1: FormField(label="Github", input_type="text"),
        2: FormField(label="Github", input_type="checkbox"),
    }
    assert match_field(saved, live) is None
    assert match_field(saved, live, profile_link=True) == 1


def test_duplicate_fields_require_unambiguous_locator() -> None:
    locator = LocatorCandidate(strategy="css", value="#first")
    saved = FormField(label="First name*", input_type="text", locators=[locator])
    first = saved.model_copy(update={"label": " FIRST NAME "})
    second = saved.model_copy(update={"locators": []})
    assert match_field(saved, {1: first, 2: second}) == 1
    assert match_field(saved, {1: first, 2: first}) is None


@pytest.mark.parametrize(
    ("kind", "options", "text", "expected"),
    [
        ("select", ["Yes", "No"], "2", "No"),
        ("checkbox", [], "YES", True),
        ("checkbox", [], "", None),
        ("number", [], "10.5", "10.5"),
        ("number", [], "about ten", None),
        ("checkbox_group", ["One", "Two"], "1,1", None),
    ],
)
def test_terminal_response_parsing(
    kind: str, options: list[str], text: str, expected: str | bool | None
) -> None:
    field = FormField(input_type=kind, options=options)
    answer = parse_manual_answer(field, text)
    assert answer == expected
    assert valid_manual_answer(field, answer) is (answer is not None)


async def test_terms_require_a_confirmed_affirmative_terminal_answer() -> None:
    field = FormField(
        label="I agree with the terms and conditions", required=True, input_type="checkbox"
    )
    cache = Mock()
    cache.manual_key.return_value = "confirmed"
    logger = Mock()
    assert not allows_direct_answer(field, "agree_to_terms")
    assert await prompt_required_answer(1, field, lambda _: False, cache, {}, logger) is None
    answer = await prompt_required_answer(1, field, lambda _: True, cache, {}, logger)
    assert answer is not None and answer.user_supplied and answer.value is True
    assert answer.cache_key == "confirmed"
    cache.save.assert_not_called()
