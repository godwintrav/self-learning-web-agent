from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from playwright.async_api import Browser, Page, async_playwright


@asynccontextmanager
async def open_page(
    headless: bool = False, *, storage_state: Path | None = None
) -> AsyncIterator[Page]:
    """Launch isolated Chromium, optionally initialized with a saved sign-in."""
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(headless=headless)
        context = await browser.new_context(
            accept_downloads=False,
            service_workers="block",
            storage_state=storage_state,
        )
        page = await context.new_page()
        try:
            yield page
        finally:
            await context.close()
            await browser.close()
