import hashlib
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from playwright.async_api import Locator, Page, Request, Route
from playwright.async_api import TimeoutError as PlaywrightTimeout

from near_zero_agent.browser.controller import open_page
from near_zero_agent.browser.inspector import inspect_page
from near_zero_agent.config.settings import settings
from near_zero_agent.models.page import FormField


def load_profile(path: Path) -> dict[str, str | bool]:
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile, dict) or any(
        not isinstance(value, (str, bool)) for value in profile.values()
    ):
        raise ValueError("Use a JSON object of string and boolean profile values.")
    first, last = profile.get("first_name"), profile.get("last_name")
    if "full_name" not in profile and isinstance(first, str) and isinstance(last, str):
        profile["full_name"] = f"{first.strip()} {last.strip()}".strip()
    return profile


_ASHBY_FORM_READS = {"ApiJobPosting", "ApiOrganizationFromHostedJobsPageName"}


def _ashby_form_read(request: Request) -> bool:
    url = urlsplit(request.url)
    if (
        request.method != "POST"
        or url.scheme != "https"
        or url.netloc != "jobs.ashbyhq.com"
        or url.path != "/api/non-user-graphql"
    ):
        return False
    try:
        body = request.post_data_json
    except (ValueError, TypeError):
        return False
    if not isinstance(body, dict):
        return False
    operation = body.get("operationName")
    query = body.get("query")
    return bool(
        isinstance(operation, str)
        and operation in _ASHBY_FORM_READS
        and isinstance(query, str)
        and re.match(rf"^\s*query\s+{re.escape(operation)}\s*\(", query)
        and not re.search(r"\b(?:mutation|subscription)\b", query)
    )


async def _read_only(route: Route) -> None:
    if route.request.method in {"GET", "HEAD", "OPTIONS"} or _ashby_form_read(route.request):
        await route.continue_()
    else:
        await route.abort()


@asynccontextmanager
async def application_page(url: str) -> AsyncIterator[Page]:
    async with open_page(headless=settings.headless) as page:
        await page.route("**/*", _read_only)
        response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if response is None or not response.ok:
            raise ValueError("The application page could not be opened.")
        page.set_default_timeout(10000)
        yield page


async def application_fields(page: Page) -> dict[int, FormField]:
    snapshot = await inspect_page(page)
    return {
        index: field
        for index, field in enumerate(snapshot.fields)
        if field.locators
        and (field.required or field.input_type == "file")
        and not (field.input_type == "text" and not field.label)
    }


_SUBMIT = re.compile(r"^(submit application|submit)$", re.IGNORECASE)
_NEXT = re.compile(r"^(next|next step|continue)$", re.IGNORECASE)


@dataclass
class FormPage:
    control: Locator
    kind: Literal["next", "submit"]
    label: str
    path: str
    headings: tuple[str, ...]
    fields: dict[int, FormField]

    @property
    def field_shape(self) -> tuple[tuple[str, str, bool], ...]:
        return tuple(
            (
                " ".join((field.label or field.name or "").casefold().split()),
                field.input_type,
                field.required,
            )
            for field in self.fields.values()
        )

    @property
    def signature(self) -> str:
        content = (self.path, self.headings, self.kind, self.label, self.field_shape)
        return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def _visible_controls(page: Page, name: re.Pattern[str]) -> Locator:
    return (
        page.get_by_role("button", name=name)
        .or_(page.get_by_role("link", name=name))
        .filter(visible=True)
    )


async def _read_form_page(page: Page) -> FormPage | None:
    final = _visible_controls(page, _SUBMIT)
    onward = _visible_controls(page, _NEXT)
    submit_count, next_count = await final.count(), await onward.count()
    # A final control always takes precedence. Never advance past it.
    if submit_count > 1 or (not submit_count and next_count > 1):
        raise ValueError("The application has ambiguous navigation controls.")
    if not submit_count and not next_count:
        return None
    kind = "submit" if submit_count else "next"
    control = final if submit_count else onward
    label = await control.evaluate(
        "(el) => el.getAttribute('aria-label') || el.innerText || el.value || ''"
    )
    headings = await page.get_by_role("heading").filter(visible=True).all_text_contents()
    return FormPage(
        control,
        kind,
        " ".join(label.casefold().split()),
        urlsplit(page.url).path,
        tuple(" ".join(heading.casefold().split()) for heading in headings),
        await application_fields(page),
    )


async def current_form_page(page: Page) -> FormPage:
    try:
        await (
            _visible_controls(page, _SUBMIT)
            .or_(_visible_controls(page, _NEXT))
            .first.wait_for(timeout=10000)
        )
    except PlaywrightTimeout as exc:
        raise ValueError("No visible Next, Continue, or Submit control was found.") from exc
    current = await _read_form_page(page)
    if current is None:
        raise ValueError("The application control disappeared before inspection.")
    return current


async def _visible_invalid_fields(page: Page) -> int:
    return await page.locator("form :is(input, textarea, select):invalid:visible").count()


async def verify_pre_submit(page: Page, current: FormPage) -> None:
    if current.kind != "submit" or not await current.control.is_visible():
        raise ValueError("The expected final Submit control is missing.")
    if await _visible_invalid_fields(page):
        raise ValueError("The application did not pass the pre-submit check.")


async def advance_form(page: Page, current: FormPage) -> FormPage:
    if current.kind != "next":
        raise ValueError("The current form step has no intermediate control.")
    if await _visible_invalid_fields(page):
        raise ValueError("A required input is invalid on the current form step.")
    # Recheck the action immediately before clicking in case the live form changed.
    if await _visible_controls(page, _SUBMIT).count() or await current.control.count() != 1:
        raise ValueError("The intermediate control changed before navigation.")
    before_click = await _read_form_page(page)
    if before_click is None or before_click.kind != "next" or before_click.label != current.label:
        raise ValueError("The intermediate control changed before navigation.")
    origin = urlsplit(page.url)[:2]
    await before_click.control.click()
    deadline = monotonic() + 10
    while monotonic() < deadline:
        if urlsplit(page.url)[:2] != origin:
            raise ValueError("The application navigated to a different origin.")
        # During document navigation the browser can briefly have no stable DOM.
        try:
            following = await _read_form_page(page)
        except PlaywrightTimeout:
            following = None
        if following is not None:
            old_fields, new_fields = set(before_click.field_shape), set(following.field_shape)
            if (
                following.path != before_click.path
                or following.headings != before_click.headings
                or following.kind != before_click.kind
                or (old_fields - new_fields and new_fields - old_fields)
            ):
                return following
        await page.wait_for_timeout(150)
    raise ValueError("Next did not produce a verified page transition.")
