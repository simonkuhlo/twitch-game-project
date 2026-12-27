"""The card game in a running system (see the root ``conftest.py``)."""

import pytest
from playwright.sync_api import Page, expect

from tg_runtime.testing import RunningSystem, StartSystem

DEMO = '[settings]\ncollections = ["demo"]\n'


@pytest.fixture
def live(start_system: StartSystem, request: pytest.FixtureRequest) -> RunningSystem:
    """A running system with the demo cards; other variants by parameter."""
    match getattr(request, "param", "demo cards"):
        case "demo cards":
            return start_system({"cards": DEMO})
        case "starter weapon":
            weapon = 'starter_cards = { "demo/pocket_pistol" = 1 }\n'
            return start_system({"cards": DEMO + weapon})
        case "no cards":
            return start_system({"cards": ""}, demo_files=False)
        case "no cards, same port":
            return start_system({"cards": ""}, demo_files=False, keep_player_port=True)
        case variant:
            raise ValueError(variant)


@pytest.fixture
def logged_in(live: RunningSystem, page: Page) -> None:
    """``page`` is logged in as a player who is also an admin."""
    page.goto(live.player_url)
    page.get_by_placeholder("Viewer name").fill("tester")
    page.get_by_role("button", name="Log in").click()
    expect(page.locator(".who")).to_have_text("tester")
