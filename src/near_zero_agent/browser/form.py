import json
import re
from pathlib import Path

from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from near_zero_agent.models.field_semantics import is_current_location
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


async def is_identifiable(page: Page, field: FormField) -> bool:
    count = await field_locator(page, field).count()
    return count == (
        len(field.options) if field.input_type in {"radio_group", "checkbox_group"} else 1
    )


async def read_options(page: Page, field: FormField, control: Locator) -> list[str]:
    if field.input_type != "combobox":
        return field.options
    await control.click()
    if await control.get_attribute("aria-expanded") == "false":
        await control.press("ArrowDown")
    menu = page.get_by_role("option")
    try:
        await menu.first.wait_for(timeout=1200)
    except PlaywrightTimeout:
        if await control.get_attribute("aria-expanded") != "true":
            await control.press("ArrowDown")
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
    if kind == "checkbox_group":
        selected = json.loads(value) if isinstance(value, str) else None
        options = await control.evaluate_all(
            "(nodes) => nodes.map(el => el.labels?.[0]?.innerText.trim() || el.value)"
        )
        if (
            not isinstance(selected, list)
            or not selected
            or any(options.count(option) != 1 for option in selected)
        ):
            return False
        for index, option in enumerate(options):
            box = control.nth(index)
            desired = option in selected
            if await box.is_checked() == desired:
                continue
            if await box.get_attribute("aria-hidden") == "true":
                wrapper = box.locator('xpath=ancestor::*[@role="checkbox"][1]')
                if await wrapper.count() != 1:
                    return False
                await wrapper.click()
            else:
                await box.set_checked(desired)
        checked = await control.evaluate_all("(nodes) => nodes.map(el => el.checked)")
        return checked == [option in selected for option in options]
    if kind == "checkbox":
        if not isinstance(value, bool):
            return False
        if await control.is_checked() == value:
            return True
        if await control.is_visible():
            await control.set_checked(value)
        else:
            await control.focus()
            if not await control.evaluate("el => el === document.activeElement"):
                return False
            await control.press("Space")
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
    if not answer and isinstance(value, bool) and kind in {"combobox", "select", "radio_group"}:
        answer = "Yes" if value else "No"
    if not answer:
        return False
    if kind == "radio_group":
        options = await control.evaluate_all(
            "(nodes) => nodes.map(el => el.labels?.[0]?.innerText.trim() || el.value)"
        )
        if answer == "Eastern Time" and mapping.profile_key == "time_zone" and "EST" in options:
            answer = "EST"
        matches = [
            index for index, option in enumerate(options) if option.casefold() == answer.casefold()
        ]
        if len(matches) != 1:
            return False
        selected = control.nth(matches[0])
        if await selected.get_attribute("aria-hidden") == "true":
            wrapper = selected.locator('xpath=ancestor::*[@role="radio"][1]')
            label = selected.locator("xpath=ancestor::label[1]")
            if await wrapper.count() == 1:
                await wrapper.click()
                # Some custom widgets update ARIA state before the native answer.
                if (
                    not await selected.is_checked()
                    and await wrapper.get_attribute("aria-checked") == "true"
                ):
                    option_text = wrapper.get_by_text(options[matches[0]], exact=True)
                    if await option_text.count() == 1:
                        await option_text.click()
            elif await label.count() == 1:
                await label.click()
            else:
                return False
            try:
                await selected.and_(page.locator(":checked")).wait_for(
                    state="attached", timeout=2000
                )
            except PlaywrightTimeout:
                return False
        else:
            await selected.check()
        return await selected.is_checked()

    location = (
        mapping.profile_key == "city" and isinstance(value, str) and is_current_location(field)
    )
    if kind == "select":
        native_options = await control.locator("option").all_text_contents()
        if location and answer not in native_options and "Other" in native_options:
            follow_up = await _other_location_field(page, control)
            if follow_up is None:
                return False
            await control.select_option(label="Other")
            return await control.locator(
                "option:checked"
            ).inner_text() == "Other" and await _fill_other_location(follow_up, answer)
        await control.select_option(label=answer)
        return await control.locator("option:checked").inner_text() == answer
    if kind == "combobox":
        await control.click()
        options = page.get_by_role("option")
        if await control.get_attribute("aria-expanded") == "false":
            await control.press("ArrowDown")
        if not await page.get_by_role("option", name=answer, exact=True).count() and isinstance(
            value, str
        ):
            await control.fill(answer.split(",", 1)[0])
            try:
                await options.first.wait_for(timeout=3000 if location else 8000)
            except PlaywrightTimeout:
                if not location:
                    raise

        option = page.get_by_role("option", name=answer, exact=True)
        if not await option.count() and isinstance(value, str):
            option = page.get_by_role(
                "option",
                name=re.compile(rf"\b{re.escape(answer)}\b", re.IGNORECASE),
            )
        follow_up = None
        if location and not await option.count():
            # Clear the search filter before looking for the form's explicit fallback.
            await control.fill("")
            if await control.get_attribute("aria-expanded") == "false":
                await control.press("ArrowDown")
            other = page.get_by_role("option", name="Other", exact=True)
            follow_up = await _other_location_field(page, control)
            if follow_up is not None:
                try:
                    await other.wait_for(timeout=1800)
                except PlaywrightTimeout:
                    return False
                option = other
        if await option.count() != 1:
            return False
        selected = (await option.inner_text()).strip()
        flag = (
            await option.locator('[class*="iti__flag"]').get_attribute("class")
            if (await option.locator('[class*="iti__flag"]').count())
            else None
        )
        await option.click()
        verified = await control.evaluate(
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
        return bool(verified) and (
            follow_up is None or await _fill_other_location(follow_up, answer)
        )

    if kind not in {"text", "email", "tel", "url", "number", "textarea", "search"}:
        return False
    await control.fill(answer)
    actual = await control.input_value()
    if kind == "tel":
        return re.sub(r"\D", "", actual) == re.sub(r"\D", "", answer)
    return actual == answer


async def _other_location_field(page: Page, control: Locator) -> Locator | None:
    form = page.locator("form").filter(has=control)
    if await form.count() != 1:
        return None
    location = form.get_by_role(
        "combobox", name=re.compile(r"current location|location \(city\)", re.IGNORECASE)
    )
    follow_up = form.locator("input:not([type=hidden]), textarea").and_(
        form.get_by_label(
            re.compile(r"""^if\s+["'“”]?other["'“”]?,?\s+please specify[:*]?\s*$""", re.IGNORECASE)
        )
    )
    if await location.count() != 1 or await follow_up.count() != 1:
        return None
    return follow_up


async def _fill_other_location(follow_up: Locator, answer: str) -> bool:
    try:
        await follow_up.fill(answer, timeout=2500)
    except PlaywrightTimeout:
        return False
    return await follow_up.input_value() == answer
