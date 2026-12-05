import re
from pathlib import Path

from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from near_zero_agent.models.page import FormField
from near_zero_agent.models.workflow import FieldMapping


def field_locator(page: Page, field: FormField) -> Locator:
    candidate = field.locators[0]
    if candidate.strategy == "css":
        return page.locator(candidate.value)
    if candidate.strategy == "test_id":
        return page.get_by_test_id(candidate.value)
    if candidate.strategy == "placeholder":
        return page.get_by_placeholder(candidate.value, exact=True)
    return page.get_by_label(candidate.value, exact=True)


async def read_options(page: Page, field: FormField, control: Locator) -> list[str]:
    if field.input_type != "combobox":
        return field.options
    await control.click()
    menu = page.get_by_role("option")
    try:
        await menu.first.wait_for(timeout=1200)
    except PlaywrightTimeout:
        await control.press("Escape")
        return []
    options = await menu.all_text_contents()
    await control.press("Escape")
    return [option.strip() for option in options]


async def fill_and_verify(
    page: Page,
    field: FormField,
    mapping: FieldMapping,
    value: str | bool,
    profile_directory: Path,
) -> bool:
    control = field_locator(page, field)
    kind = field.input_type
    if kind == "checkbox":
        if not isinstance(value, bool):
            return False
        await control.set_checked(value)
        return await control.is_checked() == value
    if kind == "file":
        if not isinstance(value, str) or mapping.profile_key != "resume_path":
            return False
        path = profile_directory / value
        if not path.is_file():
            raise ValueError("A résumé path in the profile does not point to a file.")
        # Some upload widgets clear or replace the input after handling its change.
        # Capture the browser's file selection before that handler runs.
        await control.evaluate(
            """el => document.addEventListener('change', event => {
                if (event.target === el) el.dataset.selectedFilename = el.files?.[0]?.name;
            }, {capture: true, once: true})"""
        )
        original = await control.element_handle()
        await control.set_input_files(path.resolve(), timeout=5000)
        return (
            await original.evaluate("(el) => el.files?.[0]?.name || el.dataset.selectedFilename")
            == path.name
        )

    answer = (
        (mapping.true_option if value else mapping.false_option)
        if isinstance(value, bool)
        else value
    )
    if not answer and isinstance(value, bool) and kind in {"combobox", "select"}:
        answer = "Yes" if value else "No"
    if not answer:
        return False
    if kind == "select":
        await control.select_option(label=answer)
        return await control.locator("option:checked").inner_text() == answer
    if kind == "combobox":
        await control.click()
        options = page.get_by_role("option")
        if not await page.get_by_role("option", name=answer, exact=True).count() and isinstance(
            value, str
        ):
            await control.fill(answer.split(",", 1)[0])
            await options.first.wait_for(timeout=8000)

        option = page.get_by_role("option", name=answer, exact=True)
        if not await option.count() and isinstance(value, str):
            option = page.get_by_role(
                "option",
                name=re.compile(rf"\b{re.escape(answer)}\b", re.IGNORECASE),
            )
        if await option.count() != 1:
            return False
        selected = (await option.inner_text()).strip()
        flag = (
            await option.locator('[class*="iti__flag"]').get_attribute("class")
            if (await option.locator('[class*="iti__flag"]').count())
            else None
        )
        await option.click()
        return await control.evaluate(
            """(el, [selected, flag]) => {
                const group = el.closest('.select__control');
                const display = group?.querySelector('.select__single-value');
                if (flag) return [...(display?.querySelectorAll('[class]') ?? [])]
                    .some(node => flag.split(' ').filter(c => c !== 'iti__flag')
                        .some(c => node.classList.contains(c)));
                const text = display?.textContent.trim() || el.value.trim();
                return text === selected;
            }""",
            [selected, flag],
        )

    if kind not in {"text", "email", "tel", "url", "number", "textarea", "search"}:
        return False
    await control.fill(answer)
    actual = await control.input_value()
    if kind == "tel":
        return re.sub(r"\D", "", actual) == re.sub(r"\D", "", answer)
    return actual == answer
