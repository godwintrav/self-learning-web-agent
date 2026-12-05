import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import Locator, Page, Request, Route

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
async def application_page(url: str) -> AsyncIterator[tuple[Page, Locator]]:
    async with open_page(headless=settings.headless) as page:
        await page.route("**/*", _read_only)
        response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if response is None or not response.ok:
            raise ValueError("The application page could not be opened.")
        submit = page.get_by_role(
            "button", name=re.compile(r"^(submit application|submit)$", re.IGNORECASE)
        )
        await submit.wait_for(timeout=10000)
        page.set_default_timeout(10000)
        yield page, submit


async def application_fields(page: Page) -> dict[int, FormField]:
    snapshot = await inspect_page(page)
    return {
        index: field
        for index, field in enumerate(snapshot.fields)
        if field.locators
        and (field.required or field.input_type == "file")
        and not (field.input_type == "text" and not field.label)
    }


async def verify_pre_submit(page: Page, submit: Locator) -> None:
    if not await submit.is_visible() or await page.locator("form :invalid").count():
        raise ValueError("The application did not pass the pre-submit check.")
