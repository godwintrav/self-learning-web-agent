import asyncio
import json
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

SESSION_ROOT = Path("data/browser-sessions")


def _session_directory(name: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
        raise ValueError("Use a session name of 1–64 letters, digits, hyphens, or underscores.")
    return SESSION_ROOT / name


def session_state(name: str) -> Path:
    path = _session_directory(name) / "state.json"
    if not path.is_file():
        raise ValueError(f"Session {name!r} has no saved sign-in. Run nzwa login first.")
    return path


async def login(url: str, name: str, confirm: Callable[[], bool]) -> bool:
    target = urlsplit(url)
    if target.scheme not in {"https", "http"} or not target.hostname:
        raise ValueError("Use an HTTP or HTTPS sign-in URL.")
    directory = _session_directory(name)
    SESSION_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    SESSION_ROOT.chmod(0o700)
    directory.mkdir(exist_ok=True, mode=0o700)
    directory.chmod(0o700)
    profile = directory / "chromium"
    profile.mkdir(exist_ok=True, mode=0o700)
    profile.chmod(0o700)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(profile, headless=False)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if not await asyncio.to_thread(confirm):
                return False
            state = await context.storage_state(indexed_db=True)
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory, delete=False
            ) as file:
                temporary = Path(file.name)
                try:
                    json.dump(state, file)
                    file.flush()
                    temporary.replace(directory / "state.json")
                finally:
                    temporary.unlink(missing_ok=True)
            return True
        finally:
            await context.close()
