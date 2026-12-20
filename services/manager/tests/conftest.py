"""Fixtures for the browser tests (``@pytest.mark.browser``, ``test_browser.py``).

They need Chromium for Playwright, installed once with ``uv run playwright install chromium``;
without it they are skipped with that hint. On CI (the ``CI`` environment variable is set,
as GitHub Actions does) a missing Chromium is an error instead, so the tests can't be skipped
there by accident.

Playwright's sync API runs its own event loop in this thread while it is started, and
pytest-asyncio can't run async tests while that loop exists. So Playwright is started per
test *module* (and stopped when the module is done), not per session as the
``pytest-playwright`` plugin does it.
"""

import os
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError

MISSING_BROWSER = (
    "Chromium for Playwright isn't installed: run `uv run playwright install chromium`"
)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        try:
            launched = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error):
                if os.environ.get("CI"):
                    pytest.fail(MISSING_BROWSER)
                pytest.skip(MISSING_BROWSER)
            raise
        yield launched
        launched.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    """A fresh browser context (no cookies from other tests) with one page."""
    context = browser.new_context()
    yield context.new_page()
    context.close()
