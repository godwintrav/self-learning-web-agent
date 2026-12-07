import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import Page

from near_zero_agent.models.form_identity import application_key


def load_job_context(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    context = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(context, dict) or any(
        key not in {"company", "role", "country", "description"}
        or not isinstance(value, str)
        or not value.strip()
        for key, value in context.items()
    ):
        raise ValueError(
            "Job context must contain text for company, role, country, or description."
        )
    return {
        key: value.strip()[: 2200 if key == "description" else 250]
        for key, value in context.items()
    }


async def job_context(
    page: Page, original_url: str, supplied: dict[str, str] | None = None
) -> dict[str, str]:
    # Only public page context, gathered before any profile fields are filled.
    heading = (
        await page.get_by_role("heading", level=1).first.text_content()
        if (await page.get_by_role("heading", level=1).count())
        else ""
    )
    paragraphs = await page.locator("main p, main li, article p, article li").evaluate_all(
        "(nodes) => nodes.filter(node => !node.closest('form')).map(node => node.innerText)"
    )
    posting = await page.locator('script[type="application/ld+json"]').evaluate_all(
        """nodes => {
          for (const node of nodes) {
            try {
              const data = JSON.parse(node.textContent);
              const posting = (Array.isArray(data) ? data : [data, ...(data['@graph'] || [])]).find(x => x?.['@type'] === 'JobPosting');
              if (posting) {
                const address = posting.jobLocation?.address;
                return {company: posting.hiringOrganization?.name, role: posting.title,
                        country: address?.addressCountry,
                        description: typeof posting.description === 'string'
                          ? new DOMParser().parseFromString(posting.description, 'text/html').body.textContent
                          : undefined};
              }
            } catch {}
          }
          return {};
        }"""
    )
    title = (await page.title()).strip()[:250]
    heading = " ".join((heading or "").split())[:350]
    if heading and not posting.get("company"):
        for separator in (" - ", " @ ", " | "):
            prefix = heading + separator
            if title.startswith(prefix):
                company = title.removeprefix(prefix)
                if company and company.casefold() not in {"application", "careers", "jobs"}:
                    posting["company"] = company
                break
    parts = urlsplit(page.url)
    return {
        "url": application_key(original_url),
        "public_route": urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
        "title": title,
        "heading": heading,
        "description": " ".join(text for text in paragraphs if isinstance(text, str))[:2200],
        **{
            key: " ".join(value.split())[: 2200 if key == "description" else 250]
            for key, value in posting.items()
            if isinstance(value, str) and value.strip()
        },
        **(supplied or {}),
    }
