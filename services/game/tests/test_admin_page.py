"""The admin area in a real browser, with a demo feature: addresses, menu, player list, tabs."""

import asyncio
import os
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from playwright.sync_api import Dialog, Page, expect, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from tg_contracts import Viewer
from tg_game.web import SessionStore, ThemeSettings, WebSettings, create_app
from tg_runtime import (
    AdminContribution,
    AdminModule,
    EmbeddedServer,
    PlayerRow,
    WebContribution,
)

pytestmark = pytest.mark.browser

MODULES = {
    "index.html": "<p>demo</p>",
    "wins.js": """
import { html } from "/static/player.js";
export const PlayerTab = ({ player }) => html`<p>Wins of ${player.display_name}</p>`;
""",
    "notes.js": """
import { html } from "/static/player.js";
export const PlayerTab = ({ player }) => html`<p>Notes on ${player.display_name}</p>`;
""",
    "editor.js": """
import { html, useRef, useLeaveGuard } from "/static/player.js";
export function AdminPage() {
  const text = useRef("");
  useLeaveGuard(() => text.current !== "", () => "Lose the text?");
  return html`<input aria-label="Text" onInput=${(e) => { text.current = e.target.value; }} />`;
}
""",
    "tune.js": """
import { html, pathBelow, useLocation } from "/static/player.js";
export function AdminPage({ base }) {
  const { path } = useLocation();
  return html`<a href=${`${base}/deep`}>Deeper</a><p>Below: ${pathBelow(path, base).join()}</p>`;
}
""",
    "filter.html": """<!doctype html><div id="app"></div><script type="module">
import { html, render, Choice, useQueryState } from "/static/player.js";
function Filter() {
  const [{ kind }, set] = useQueryState({ kind: "all" });
  const options = [["all", "All"], ["few", "Few"]];
  return html`
    <${Choice} label="Kind" value=${kind} options=${options}
      onChange=${(v) => set({ kind: v })} />
    <p>Shown: ${kind}</p>`;
}
render(html`<${Filter} />`, document.getElementById("app"));
</script>""",
}
HOLD_EFFECTS = """
const held = [], later = window.setTimeout;
window.requestAnimationFrame = (run) => held.push(run);
window.setTimeout = (run, ms, ...args) => (ms <= 100 ? held.push(run) : later(run, ms, ...args));
window.releaseEffects = () => {
  window.setTimeout = later;
  held.splice(0).forEach((run) => run());
};
"""
"""Preact runs effects after the next frame, or a short timeout. This makes them wait."""
PLAYERS = [("1", "Alice", 2), ("2", "Bob", 11), ("dev-Cy", "Cy", 5)]


async def find_players(query: str) -> list[PlayerRow]:
    return [
        PlayerRow(Viewer(id=id, login=name.lower(), display_name=name), {"wins": wins})
        for id, name, wins in PLAYERS
        if query.lower() in name.lower()
    ]


def demo_app(tmp_path: Path, sessions: SessionStore) -> FastAPI:
    pages = tmp_path / "pages"
    pages.mkdir()
    for name, text in MODULES.items():
        (pages / name).write_text(text, encoding="utf-8")

    def module(key: str, title: str) -> AdminModule:
        return AdminModule(key=key, title=title, module=f"/f/demo/{key}.js")

    admin = AdminContribution(
        feature="demo",
        title="Demo",
        tabs=(module("wins", "Wins"), module("notes", "Notes")),
        find_players=find_players,
        columns={"wins": "Won"},
        pages=(module("editor", "Editor"),),
        tools=(module("tune", "Tuning"),),
    )
    web = WebContribution(feature="demo", title="Demo", pages_dir=pages)
    themes = {
        "plain": ThemeSettings(title="Plain"),
        "night": ThemeSettings(title="Night", css="night.css"),
    }
    settings = WebSettings(dev_login=True, admins=["dev-Boss"], themes=themes)
    return create_app(settings, sessions, None, [web], [admin])


@pytest.fixture
def url(tmp_path: Path) -> Iterator[str]:
    """The player page on a free port, in its own thread."""
    ports: list[int] = []
    ready, stop = threading.Event(), threading.Event()

    async def serve() -> None:
        sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
        app = demo_app(tmp_path, sessions)
        async with EmbeddedServer(app, host="127.0.0.1", port=0, graceful_timeout=1) as server:
            assert server.port is not None
            ports.append(server.port)
            ready.set()
            await asyncio.to_thread(stop.wait)
        await sessions.close()

    thread = threading.Thread(target=lambda: asyncio.run(serve()))
    thread.start()
    try:
        assert ready.wait(10)
        yield f"http://localhost:{ports[0]}"
    finally:
        stop.set()
        thread.join(10)


@pytest.fixture
def page(url: str) -> Iterator[Page]:
    """Logged in as an admin."""
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error) and not os.environ.get("CI"):
                pytest.skip("run `uv run playwright install chromium` once")
            raise
        page = browser.new_page()
        page.goto(url)
        page.get_by_placeholder("Viewer name").fill("Boss")
        page.get_by_role("button", name="Log in").click()
        expect(page.locator(".who")).to_have_text("Boss")
        yield page
        browser.close()


def names(page: Page) -> list[str]:
    return page.locator(".data-table tbody tr td:first-child").all_inner_texts()


def test_players_are_searched_and_sorted_and_the_address_keeps_it(url: str, page: Page):
    page.goto(f"{url}/admin")
    expect(page).to_have_url(f"{url}/admin/players")
    expect(page.locator(".data-table tbody tr")).to_have_count(3)
    page.get_by_role("button", name="Won").click()
    expect(page.get_by_role("columnheader", name="Won")).to_have_attribute(
        "aria-sort", "descending"
    )
    expect(page.locator(".data-table tbody tr").first).to_contain_text("Bob")
    assert names(page) == ["Bob", "Cy", "Alice"], "the most first"
    page.get_by_role("button", name="Won").click()
    expect(page.locator(".data-table tbody tr").first).to_contain_text("Alice")

    page.get_by_placeholder("Search by name or login").fill("b")
    expect(page.locator(".data-table tbody tr")).to_have_count(1)
    page.reload()
    expect(page.get_by_placeholder("Search by name or login")).to_have_value("b")
    expect(page.locator(".data-table tbody tr")).to_have_count(1)
    assert names(page) == ["Bob"]


def test_a_player_has_tabs_with_addresses(url: str, page: Page):
    page.goto(f"{url}/admin/players?q=c")
    page.evaluate("window.stayed = true")
    page.get_by_role("link", name="Cy").click()
    expect(page).to_have_url(f"{url}/admin/players/dev-Cy/demo/wins")
    expect(page.get_by_text("Wins of Cy")).to_be_visible()
    page.get_by_role("link", name="Notes").click()
    expect(page.get_by_text("Notes on Cy")).to_be_visible()
    expect(page).to_have_title("Cy · Admin")

    page.go_back()
    expect(page.get_by_text("Wins of Cy")).to_be_visible()
    page.go_back()
    expect(page.get_by_placeholder("Search by name or login")).to_have_value("c")
    page.go_forward()
    page.go_forward()
    expect(page.get_by_text("Notes on Cy")).to_be_visible()
    assert page.evaluate("window.stayed") is True, "page switches, not new page loads"
    page.reload()
    expect(page.get_by_text("Notes on Cy")).to_be_visible()

    page.goto(f"{url}/admin/players/nobody")
    expect(page.get_by_text("There is no such player.")).to_be_visible()


def test_pages_and_tools_are_in_the_menu_and_have_addresses_below(url: str, page: Page):
    page.goto(f"{url}/admin")
    menu = page.get_by_role("navigation", name="Admin area")
    expect(menu.get_by_role("link")).to_have_text(["Players", "Editor", "Tuning"])
    menu.get_by_role("link", name="Tuning").click()
    page.get_by_role("link", name="Deeper").click()
    expect(page).to_have_url(f"{url}/admin/f/demo/tune/deep")
    expect(page.get_by_text("Below: deep")).to_be_visible()
    expect(menu.get_by_role("link", name="Tuning")).to_have_attribute("aria-current", "page")

    page.goto(f"{url}/admin/f/demo/nope")
    expect(page.get_by_text("There is no such page.")).to_be_visible()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("?player=2", "/players/2/demo/wins"),
        ("?tool=demo/tune", "/f/demo/tune"),
        ("?tool=demo%2Ftune", "/f/demo/tune"),
        ("?q=bob", "/players?q=bob"),
    ],
)
def test_old_addresses_still_work(url: str, page: Page, old: str, new: str):
    page.goto(f"{url}/admin{old}")
    expect(page).to_have_url(re.compile(re.escape(f"{url}/admin{new}") + "$"))


def test_leaving_with_unsaved_changes_asks_first(url: str, page: Page):
    answers = iter([False, False, True])
    questions: list[str] = []

    def answer(dialog: Dialog) -> None:
        questions.append(dialog.message)
        if next(answers):
            dialog.accept()
        else:
            dialog.dismiss()

    page.on("dialog", answer)
    page.goto(f"{url}/admin")
    page.get_by_role("link", name="Editor").click()
    page.get_by_label("Text").fill("unsaved")
    page.get_by_role("link", name="Players").click()
    expect(page).to_have_url(f"{url}/admin/f/demo/editor")
    page.go_back()
    expect(page).to_have_url(f"{url}/admin/f/demo/editor")
    expect(page.get_by_label("Text")).to_have_value("unsaved")
    page.get_by_role("link", name="Players").click()
    expect(page).to_have_url(f"{url}/admin/players")
    assert questions == ["Lose the text?"] * 3


def test_a_filter_changed_before_the_effects_ran_is_shown(page: Page, url: str):
    page.add_init_script(HOLD_EFFECTS)
    page.goto(f"{url}/f/demo/filter.html")
    expect(page.get_by_text("Shown: all")).to_be_visible()
    page.get_by_label("Kind").select_option("few")
    expect(page).to_have_url(re.compile(r"\?kind=few$"))
    page.evaluate("releaseEffects()")
    expect(page.get_by_text("Shown: few")).to_be_visible()


def test_a_theme_applies_at_once_and_stays(url: str, page: Page):
    page.goto(f"{url}/admin/f/demo/editor")
    page.get_by_label("Text").fill("unsaved")
    body = page.locator("body")
    standard, night = "rgb(222, 210, 187)", "rgb(27, 24, 20)"
    expect(body).to_have_css("background-color", standard)

    page.get_by_label("Theme").select_option(label="Night")
    expect(body).to_have_css("background-color", night)
    page.get_by_label("Theme").select_option(label="Plain")
    expect(body).to_have_css("background-color", standard)
    page.get_by_label("Theme").select_option(label="Night")
    expect(body).to_have_css("background-color", night)
    expect(page.get_by_label("Text")).to_have_value("unsaved")

    page.goto(url)
    expect(body).to_have_css("background-color", night)
    expect(page.get_by_label("Theme")).to_have_value("night")
    page.get_by_role("button", name="Log out").click()
    expect(page.get_by_label("Theme")).to_have_value("night")
