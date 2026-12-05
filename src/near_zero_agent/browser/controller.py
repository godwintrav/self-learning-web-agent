from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from playwright.async_api import Browser, Page, async_playwright


@asynccontextmanager
async def open_page(headless: bool = False) -> AsyncIterator[Page]:
    """Launch an isolated Chromium instance and yield a page."""
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(headless=headless)
        context = await browser.new_context(accept_downloads=False)
        page = await context.new_page()
        try:
            yield page
        finally:
            await context.close()
            await browser.close()
