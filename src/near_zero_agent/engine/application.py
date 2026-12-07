import hashlib
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit

from playwright.async_api import Locator, Page, Request, Route
from playwright.async_api import TimeoutError as PlaywrightTimeout

from near_zero_agent.browser.controller import open_page
from near_zero_agent.browser.inspector import inspect_page
from near_zero_agent.config.settings import settings
from near_zero_agent.engine.job_context import job_context
from near_zero_agent.engine.profile_answers import add_rate_equivalents
from near_zero_agent.models.page import FormField
from near_zero_agent.observability.run_logger import RunLogger


def load_profile(path: Path) -> dict[str, str | bool]:
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile, dict) or any(
        not isinstance(value, (str, bool)) for value in profile.values()
    ):
        raise ValueError("Use a JSON object of string and boolean profile values.")
    first, last = profile.get("first_name"), profile.get("last_name")
    if "full_name" not in profile and isinstance(first, str) and isinstance(last, str):
        profile["full_name"] = f"{first.strip()} {last.strip()}".strip()
    add_rate_equivalents(profile)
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
        await page.context.route("**/*", _read_only)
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


def field_identity(field: FormField) -> tuple[str, str, str]:
    locator = field.locators[0].value if field.locators else ""
    return field.input_type, field.label or field.name or "", locator


_SUBMIT = re.compile(r"^(submit application|submit)$", re.IGNORECASE)
_NEXT = re.compile(r"^(next|next step|continue)$", re.IGNORECASE)
_APPLY = re.compile(
    r"^(apply|apply now|apply for this job|apply for this position)$", re.IGNORECASE
)
_OVERVIEW = re.compile(r"^(overview|job description|job details|back to job)$", re.IGNORECASE)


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


def _public_destination(base: str, href: str) -> str | None:
    target = urljoin(base, href)
    parts = urlsplit(target)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        return None
    return target


def _posting_details(context: dict[str, str]) -> dict[str, str]:
    details = {
        key: context[key]
        for key in ("company", "role", "country", "description")
        if context.get(key, "").strip()
    }
    if context.get("heading") and "role" not in details:
        details["role"] = context["heading"]
    return details


async def _posting_context(page: Page, url: str) -> dict[str, str]:
    # An Apply link can render before a client-side posting has hydrated.
    try:
        await page.wait_for_function(
            """() => {
              const text = [...document.querySelectorAll('main p, article p')]
                .some(node => !node.closest('form') && (node.innerText || '').trim().length >= 25);
              const structured = [...document.querySelectorAll('script[type="application/ld+json"]')]
                .some(node => node.textContent.includes('"JobPosting"'));
              return text || structured;
            }""",
            timeout=4000,
        )
    except PlaywrightTimeout:
        pass
    return _posting_details(await job_context(page, url))


async def _overview_context(page: Page) -> dict[str, str]:
    location = urlsplit(page.url)
    path = location.path.rstrip("/")
    parent, _, suffix = path.rpartition("/")
    if suffix not in {"apply", "application"} or not parent:
        return {}
    links = page.get_by_role("link", name=_OVERVIEW).filter(visible=True)
    present = await links.evaluate_all("(links) => links.map(link => link.getAttribute('href'))")
    same_posting = [
        target
        for href in present
        if href
        and (target := _public_destination(page.url, href))
        and urlsplit(target)[:2] == location[:2]
        and urlsplit(target).path.rstrip("/") == parent
    ]
    target = next(
        iter(same_posting),
        urlunsplit((location.scheme, location.netloc, parent, location.query, "")),
    )
    overview = await page.context.new_page()
    try:
        response = await overview.goto(target, wait_until="domcontentloaded", timeout=5000)
        resolved = urlsplit(overview.url)
        if (
            response is not None
            and response.ok
            and resolved[:2] == location[:2]
            and resolved.path.rstrip("/") == parent
        ):
            # A description route must expose an application action for the same posting.
            await _visible_controls(overview, _APPLY).first.wait_for(timeout=3500)
            return await _posting_context(overview, target)
    except PlaywrightTimeout:
        return {}
    finally:
        await overview.close()
    return {}


@asynccontextmanager
async def open_job_application(
    url: str, logger: RunLogger, *, lookup_overview: bool = True
) -> AsyncIterator[tuple[Page, str, dict[str, str]]]:
    """Resolve an employer posting or direct form to an application and public job context."""
    async with application_page(url) as page:
        form_actions = _visible_controls(page, _SUBMIT).or_(_visible_controls(page, _NEXT))
        apply = _visible_controls(page, _APPLY)
        try:
            await form_actions.or_(apply).first.wait_for(timeout=10000)
        except PlaywrightTimeout as exc:
            raise ValueError("No application form or public Apply control was found.") from exc
        if await form_actions.count():
            description = await _overview_context(page) if lookup_overview else {}
            if description:
                logger.write("job_context_discovered", {"source": "overview"})
            yield page, url, description
            return

        if await apply.count() != 1:
            raise ValueError("The posting does not expose a unique public Apply control.")
        source = urlsplit(page.url)
        description = await _posting_context(page, url)
        href = await apply.get_attribute("href")
        if href and not href.startswith("#"):
            target = _public_destination(page.url, href)
            if target is None:
                raise ValueError("Apply does not point to an HTTP application URL.")
            response = await page.goto(target, wait_until="domcontentloaded", timeout=15000)
            if response is None or not response.ok:
                raise ValueError("The employer application could not be opened.")
        else:
            # Apply is an entry action on the public posting. Final Submit remains untouched.
            await apply.click(timeout=10000)
            if len(page.context.pages) == 2:
                page = page.context.pages[-1]
                page.set_default_timeout(10000)
        await current_form_page(page)
        destination = urlsplit(page.url)
        if source[:2] != destination[:2] and not href:
            raise ValueError("The posting's Apply button led to an unexpected origin.")
        logger.write(
            "job_posting_followed",
            {
                "posting_host": source.hostname,
                "application_host": destination.hostname,
                "context_fields": sorted(description),
            },
        )
        yield page, page.url, description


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
    cookies = page.get_by_role("dialog", name=re.compile(r"^cookie consent$", re.IGNORECASE))
    decline = cookies.get_by_role("button", name=re.compile(r"^decline all$", re.IGNORECASE))
    if await decline.count() == 1 and await decline.is_visible():
        await decline.click()
        await cookies.wait_for(state="hidden", timeout=5000)
    current = await _read_form_page(page)
    if current is None:
        raise ValueError("The application control disappeared before inspection.")
    return current


async def _visible_invalid_fields(page: Page) -> list[str]:
    return await page.locator("form :is(input, textarea, select):invalid:visible").evaluate_all(
        """els => els.map(el => el.labels?.[0]?.innerText.trim()
            || el.getAttribute('aria-label')
            || el.id || el.name || 'Required form control')"""
    )


async def verify_pre_submit(page: Page, current: FormPage) -> list[str]:
    if current.kind != "submit" or not await current.control.is_visible():
        raise ValueError("The expected final Submit control is missing.")
    return await _visible_invalid_fields(page)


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
