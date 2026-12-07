import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

from playwright.async_api import Locator, Page, Request, Response, Route
from playwright.async_api import TimeoutError as PlaywrightTimeout

from near_zero_agent.browser.controller import open_page
from near_zero_agent.browser.inspector import inspect_page
from near_zero_agent.config.settings import settings
from near_zero_agent.engine.job_context import job_context
from near_zero_agent.models.page import FormField
from near_zero_agent.observability.run_logger import RunLogger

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
        await route.abort("blockedbyclient")


def _blocked_by_browser(request: Request) -> bool:
    return (request.failure or "").partition(".")[0] == "net::ERR_BLOCKED_BY_CLIENT"


BrowserHandoff = Callable[[str], bool]


def _linkedin_host(host: str | None) -> bool:
    return bool(host and (host == "linkedin.com" or host.endswith(".linkedin.com")))


async def _browser_gate(page: Page, response: Response | None = None) -> str | None:
    if response is not None and response.headers.get("cf-mitigated") == "challenge":
        return "security_challenge"
    challenge = page.locator(
        'form#challenge-form, iframe[src*="challenges.cloudflare.com"], '
        'iframe[src*="recaptcha"][title*="challenge" i], iframe[src*="hcaptcha"][title*="challenge" i]'
    )
    if await challenge.filter(visible=True).count():
        return "security_challenge"
    if _linkedin_host(urlsplit(page.url).hostname):
        return "linkedin_application"
    return None


async def _manual_browser_handoff(
    page: Page,
    reason: str,
    logger: RunLogger,
    handoff: BrowserHandoff | None,
) -> None:
    started = monotonic()
    outcome = "unavailable"
    try:
        if handoff is None or settings.headless:
            raise ValueError(
                "Browser handoff requires a visible browser. Run learn with "
                "HEADLESS=false and --interactive."
            )
        logger.write("browser_handoff_started", {"reason": reason})
        if not await asyncio.to_thread(handoff, reason):
            outcome = "cancelled"
            raise ValueError("Browser handoff was cancelled.")
        if await _browser_gate(page) == "security_challenge":
            outcome = "unresolved"
            raise ValueError("The security challenge is still visible.")
        outcome = "returned"
    finally:
        logger.write(
            "browser_handoff_finished",
            {
                "reason": reason,
                "outcome": outcome,
                "elapsed_seconds": round(monotonic() - started, 3),
                "ai_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
        )


async def _check_navigation(
    page: Page, response: Response | None, logger: RunLogger, handoff: BrowserHandoff | None
) -> bool:
    reason = await _browser_gate(page, response)
    if reason == "security_challenge" or (reason == "linkedin_application" and handoff):
        await _manual_browser_handoff(page, reason, logger, handoff)
        return True
    if response is None or not response.ok:
        raise ValueError("The application page could not be opened.")
    return False


def _linkedin_destination(base: str, href: str) -> str | None:
    destination = _public_destination(base, href)
    if destination is None:
        return None
    parts = urlsplit(destination)
    if _linkedin_host(parts.hostname):
        if parts.path.rstrip("/") not in {"/redir/redirect", "/safety/go"}:
            return None
        targets = parse_qs(parts.query).get("url", [])
        if len(targets) != 1:
            return None
        destination = _public_destination(base, targets[0])
        if destination is None:
            return None
        parts = urlsplit(destination)
    if parts.scheme != "https" or _linkedin_host(parts.hostname):
        return None
    return destination


async def _follow_linkedin_apply(page: Page, logger: RunLogger) -> Page | None:
    if not re.match(r"^/jobs/view/", urlsplit(page.url).path):
        return None
    links = page.get_by_role(
        "link", name=re.compile(r"^apply(?: now| on company website)?$", re.IGNORECASE)
    ).filter(visible=True)
    try:
        await links.first.wait_for(timeout=2500)
    except PlaywrightTimeout:
        return None
    if await links.count() != 1:
        return None
    href = await links.get_attribute("href")
    target = _linkedin_destination(page.url, href) if href else None
    if target is None:
        return None

    expected = urlsplit(target)
    existing_pages = set(page.context.pages)
    try:
        await links.click(timeout=3500)
    except PlaywrightTimeout:
        return None
    deadline = monotonic() + 8
    while monotonic() < deadline:
        opened = [tab for tab in page.context.pages if tab not in existing_pages]
        for tab in [page, *opened]:
            if tab.is_closed():
                continue
            try:
                location = urlsplit(tab.url)
                if (location.scheme, location.netloc) != (expected.scheme, expected.netloc):
                    continue
                await tab.wait_for_load_state("domcontentloaded", timeout=3500)
            except PlaywrightTimeout:
                continue
            location = urlsplit(tab.url)
            if (location.scheme, location.netloc) == (expected.scheme, expected.netloc):
                logger.write(
                    "linkedin_external_apply_followed", {"application_host": location.hostname}
                )
                return tab
        await asyncio.sleep(0.1)
    logger.write("linkedin_external_apply_unverified", {"expected_host": expected.hostname})
    return None


@asynccontextmanager
async def application_page(
    url: str, logger: RunLogger, handoff: BrowserHandoff | None, storage_state: Path | None
) -> AsyncIterator[tuple[Page, bool]]:
    async with open_page(headless=settings.headless, storage_state=storage_state) as page:
        await page.context.route("**/*", _read_only)
        response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if await _browser_gate(page, response) == "linkedin_application":
            external_page = await _follow_linkedin_apply(page, logger)
            if external_page is None:
                await _manual_browser_handoff(page, "linkedin_application", logger, handoff)
            else:
                page = external_page
                if await _browser_gate(page) == "security_challenge":
                    await _manual_browser_handoff(page, "security_challenge", logger, handoff)
            resumed = True
        else:
            resumed = await _check_navigation(page, response, logger, handoff)
        page.set_default_timeout(10000)
        yield page, resumed


async def application_fields(page: Page) -> dict[int, FormField]:
    snapshot = await inspect_page(page)
    return {
        index: field
        for index, field in enumerate(snapshot.fields)
        if field.locators
        and (
            field.required
            or (
                field.input_type == "file"
                and re.search(
                    r"\b(resume|résumé|cv)\b",
                    f"{field.label or ''} {field.name or ''}",
                    re.IGNORECASE,
                )
            )
        )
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


def _workday_apply_options(page: Page) -> Locator:
    return (
        page.get_by_role(
            "heading",
            name=re.compile(
                r"^how (?:would you like|do you want) to apply\??$|^how to apply$", re.IGNORECASE
            ),
        )
        .or_(page.get_by_role("button", name=re.compile(r"^apply manually$", re.IGNORECASE)))
        .or_(page.get_by_role("link", name=re.compile(r"^apply manually$", re.IGNORECASE)))
        .filter(visible=True)
    )


def _is_workday(page: Page) -> bool:
    host = urlsplit(page.url).hostname or ""
    return host.endswith(".myworkdayjobs.com")


def _workday_account_fields(page: Page) -> Locator:
    return page.locator('input[type="password"]:visible')


async def _check_workday_account(page: Page) -> None:
    if _is_workday(page) and await _workday_account_fields(page).count():
        raise ValueError(
            "Workday requires an account before it shows the application. "
            "This run uses a read-only browser session, so account creation and sign-in "
            "must be done separately."
        )


async def _resume_workday_application(
    page: Page, logger: RunLogger, handoff: BrowserHandoff | None
) -> None:
    if handoff is None:
        raise ValueError(
            "Choose an application method in Workday. Run learn with HEADLESS=false "
            "and --interactive."
        )
    host = urlsplit(page.url).hostname
    blocked_application_request = False

    def observe(request: Request) -> None:
        nonlocal blocked_application_request
        destination = urlsplit(request.url)
        if (
            request.method == "POST"
            and destination.hostname == host
            and destination.path.rstrip("/").endswith("/jobapplications")
            and _blocked_by_browser(request)
        ):
            blocked_application_request = True

    page.on("requestfailed", observe)
    try:
        await _manual_browser_handoff(page, "workday_application_method", logger, handoff)
        await current_form_page(page, logger, handoff)
    except ValueError as exc:
        if not blocked_application_request:
            raise
        logger.write(
            "workday_form_blocked",
            {"reason": "read_only_request_blocked", "method": "POST"},
        )
        raise ValueError(
            "Workday tried to create an application record before opening the form. "
            "The dry-run browser blocked that request."
        ) from exc
    finally:
        page.remove_listener("requestfailed", observe)


@asynccontextmanager
async def open_job_application(
    url: str,
    logger: RunLogger,
    *,
    lookup_overview: bool = True,
    handoff: BrowserHandoff | None = None,
    storage_state: Path | None = None,
) -> AsyncIterator[tuple[Page, str, dict[str, str]]]:
    """Resolve an employer posting or direct form to an application and public job context."""
    async with application_page(url, logger, handoff, storage_state) as (page, resumed):
        form_actions = _visible_controls(page, _SUBMIT).or_(_visible_controls(page, _NEXT))
        apply = _visible_controls(page, _APPLY)
        try:
            entry = form_actions.or_(apply)
            if _is_workday(page):
                entry = entry.or_(_workday_apply_options(page)).or_(_workday_account_fields(page))
            await entry.first.wait_for(timeout=10000)
        except PlaywrightTimeout as exc:
            raise ValueError("No application form or public Apply control was found.") from exc
        await _check_workday_account(page)
        if _is_workday(page) and await _workday_apply_options(page).count():
            await _resume_workday_application(page, logger, handoff)
            resumed = True
        if await form_actions.count():
            description = await _overview_context(page) if lookup_overview else {}
            if description:
                logger.write("job_context_discovered", {"source": "overview"})
            yield page, page.url if resumed else url, description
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
            await _check_navigation(page, response, logger, handoff)
        else:
            # Apply is an entry action on the public posting. Final Submit remains untouched.
            await apply.click(timeout=10000)
            if len(page.context.pages) == 2:
                page = page.context.pages[-1]
                page.set_default_timeout(10000)
        if _is_workday(page):
            form_controls = _visible_controls(page, _SUBMIT).or_(_visible_controls(page, _NEXT))
            try:
                await (
                    form_controls.or_(_workday_apply_options(page))
                    .or_(_workday_account_fields(page))
                    .first.wait_for(timeout=10000)
                )
            except PlaywrightTimeout as exc:
                raise ValueError("Workday did not show application options or a form.") from exc
            await _check_workday_account(page)
            if await _workday_apply_options(page).count():
                await _resume_workday_application(page, logger, handoff)
            else:
                await current_form_page(page, logger, handoff)
        else:
            await current_form_page(page, logger, handoff)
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


async def _dismiss_cookie_banner(
    page: Page, logger: RunLogger | None, handoff: BrowserHandoff | None
) -> bool:
    banner = (
        page.get_by_role("dialog", name=re.compile(r"cookie", re.IGNORECASE))
        .or_(
            page.locator("dialog, [role=dialog], .cookie-consent-modal").filter(
                has_text=re.compile(
                    r"cookie (?:consent|choices|preferences)|we use cookies", re.IGNORECASE
                )
            )
        )
        .filter(visible=True)
    )
    if not await banner.count():
        return False
    decline = banner.get_by_role(
        "button",
        name=re.compile(
            r"^(?:decline(?: all)?|reject(?: all| non[- ]essential(?: cookies)?)"
            r"|only (?:necessary|essential) cookies)$",
            re.IGNORECASE,
        ),
    ).filter(visible=True)
    if await decline.count() == 1:
        try:
            await decline.click(timeout=3000)
            await banner.first.wait_for(state="hidden", timeout=3000)
        except PlaywrightTimeout:
            pass
    if await banner.count():
        if logger is None or handoff is None or settings.headless:
            raise ValueError(
                "A cookie banner is blocking the form. Open a visible interactive run to dismiss it."
            )
        await _manual_browser_handoff(page, "cookie_banner", logger, handoff)
        if await banner.count():
            raise ValueError("The cookie banner is still visible.")
    elif logger is not None:
        logger.write("cookie_banner_dismissed", {"choice": "decline"})
    return True


async def current_form_page(
    page: Page, logger: RunLogger | None = None, handoff: BrowserHandoff | None = None
) -> FormPage:
    controls = _visible_controls(page, _SUBMIT).or_(_visible_controls(page, _NEXT))
    if _is_workday(page):
        controls = controls.or_(_workday_account_fields(page))
    try:
        await controls.first.wait_for(timeout=10000)
    except PlaywrightTimeout as exc:
        raise ValueError("No visible Next, Continue, or Submit control was found.") from exc
    await _check_workday_account(page)
    await _dismiss_cookie_banner(page, logger, handoff)
    current = await _read_form_page(page)
    if current is None:
        raise ValueError("The application control disappeared before inspection.")
    return current


async def _visible_invalid_fields(page: Page) -> list[str]:
    fields = page.locator("form :is(input, textarea, select):invalid:visible").or_(
        page.locator("form input[type=checkbox]:required:invalid")
    )
    return await fields.evaluate_all(
        """els => els.filter(el => el.type !== 'checkbox'
            || (el.checkVisibility() && el.getBoundingClientRect().width > 0)
            || Array.from(el.labels || []).some(label =>
                label.checkVisibility() && label.getClientRects().length))
            .map(el => el.labels?.[0]?.innerText.trim()
                || el.getAttribute('aria-label')
                || el.id || el.name || 'Required form control')"""
    )


async def verify_pre_submit(page: Page, current: FormPage) -> list[str]:
    if current.kind != "submit" or not await current.control.is_visible():
        raise ValueError("The expected final Submit control is missing.")
    return await _visible_invalid_fields(page)


async def advance_form(
    page: Page,
    current: FormPage,
    logger: RunLogger | None = None,
    handoff: BrowserHandoff | None = None,
) -> FormPage:
    if current.kind != "next":
        raise ValueError("The current form step has no intermediate control.")
    if await _visible_invalid_fields(page):
        raise ValueError("A required input is invalid on the current form step.")
    origin = urlsplit(page.url)[:2]
    await _dismiss_cookie_banner(page, logger, handoff)
    for attempt in range(2):
        # Recheck the action immediately before clicking in case the live form changed.
        if (
            urlsplit(page.url)[:2] != origin
            or await _visible_controls(page, _SUBMIT).count()
            or await current.control.count() != 1
        ):
            raise ValueError("The intermediate control changed before navigation.")
        before_click = await _read_form_page(page)
        if (
            before_click is None
            or before_click.kind != "next"
            or before_click.label != current.label
            or before_click.path != current.path
        ):
            raise ValueError("The intermediate control changed before navigation.")
        try:
            await before_click.control.click(trial=True, timeout=3500)
            break
        except PlaywrightTimeout as exc:
            if logger is not None:
                logger.write(
                    "transition_failed", {"reason": "click_timeout", "control": current.label}
                )
            if attempt or not await _dismiss_cookie_banner(page, logger, handoff):
                raise ValueError("The Next control could not be clicked.") from exc
    if await _visible_controls(page, _SUBMIT).count() or await before_click.control.count() != 1:
        raise ValueError("The intermediate control changed before navigation.")
    blocked_methods: set[str] = set()

    def collect_blocked_request(request: Request) -> None:
        if (
            _blocked_by_browser(request)
            and urlsplit(request.url)[:2] == origin
            and request.method not in {"GET", "HEAD", "OPTIONS"}
        ):
            blocked_methods.add(request.method)

    page.on("requestfailed", collect_blocked_request)
    try:
        try:
            await before_click.control.click(timeout=3500)
        except PlaywrightTimeout as exc:
            if logger is not None:
                logger.write(
                    "transition_failed",
                    {"reason": "click_completion_timeout", "control": current.label},
                )
            raise ValueError("The Next click did not complete.") from exc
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
    finally:
        page.remove_listener("requestfailed", collect_blocked_request)
    if blocked_methods:
        if logger is not None:
            logger.write(
                "transition_failed",
                {
                    "reason": "read_only_request_blocked",
                    "control": current.label,
                    "methods": sorted(blocked_methods),
                },
            )
        raise ValueError(
            "The page stayed on the same step after Next. The dry-run browser "
            "blocked a request to the application site during the transition."
        )
    if logger is not None:
        logger.write("transition_failed", {"reason": "no_page_change", "control": current.label})
    raise ValueError("Next was clicked, but the application did not change pages.")
