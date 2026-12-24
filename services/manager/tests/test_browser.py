"""Smoke tests of the real pages in Chromium: the manager UI and the player page.

A whole system runs in a background thread (its own event loop) on free ports, with its own
config and data folders. Needs ``uv run playwright install chromium`` once (see conftest.py).
"""

import asyncio
import logging
import re
import shutil
import threading
import time
import tomllib
from base64 import b64decode
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import pytest
from playwright.sync_api import Dialog, Locator, Page, expect

from tg_manager import internet
from tg_manager.manager import Manager, ManagerSettings, UiLogHandler
from tg_manager.web import WebServer

pytestmark = pytest.mark.browser

TIMEOUT_S = 20


@dataclass
class LiveSystem:
    manager_url: str
    player_url: str
    overlay_url: str
    config: Path


def write_config(root: Path) -> Path:
    config = root / "config"
    config.mkdir()
    data = (root / "data").as_posix()
    (config / "app.toml").write_text(
        f'[features]\nenabled = ["cards"]\n[storage]\ndata_dir = "{data}"\n', encoding="utf-8"
    )
    (config / "overlay.toml").write_text("port = 0\n", encoding="utf-8")
    (config / "web.toml").write_text(
        'port = 0\ndev_login = true\nadmins = ["dev-tester"]\n', encoding="utf-8"
    )
    (config / "obs.toml").write_text("enabled = false\nport = 4455\n", encoding="utf-8")
    (config / "scenarios.toml").write_text(
        'fallback = "all"\n[scenarios.all]\nactions = ["*"]\n', encoding="utf-8"
    )
    (config / "twitch.toml").write_text(
        f'token_file = "{data}/token.json"\nstate_file = "{data}/twitch.sqlite3"\n',
        encoding="utf-8",
    )
    (config / "features").mkdir()
    (config / "features" / "cards.toml").write_text(
        '[settings]\ncollections = ["demo"]\n', encoding="utf-8"
    )
    # The cards feature ships no cards; play with its tests' collection.
    demo = Path(__file__).resolve().parents[3] / "features" / "cards" / "tests" / "demo"
    shutil.copytree(demo, root / "data" / "cards" / "collections" / "demo")
    return config


@dataclass
class _Running:
    loop: asyncio.AbstractEventLoop
    stop: asyncio.Event
    system: LiveSystem


@pytest.fixture
def live(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[LiveSystem]:
    """A running system with the demo cards; with the parameter ``"no cards"``, without. With
    ``"first start"``, the guided setup wasn't finished yet."""
    config = write_config(tmp_path)
    if getattr(request, "param", None) == "no cards":
        shutil.rmtree(tmp_path / "data")
        (config / "features" / "cards.toml").unlink()
    if getattr(request, "param", None) == "first start":
        (config / "scenarios.toml").write_text(
            '[scenarios.lobby]\nscenes = ["Just Chatting"]\nactions = ["*"]\n', encoding="utf-8"
        )
    else:
        (tmp_path / "data" / "setup.json").parent.mkdir(exist_ok=True)
        (tmp_path / "data" / "setup.json").write_text("{}", encoding="utf-8")
    ready = threading.Event()
    running: list[_Running] = []
    failed: list[BaseException] = []

    async def main() -> None:
        stop = asyncio.Event()
        manager = Manager(config, ManagerSettings(port=0), environ={})
        ui_log = UiLogHandler(manager, asyncio.get_running_loop())  # as the CLI does
        logging.getLogger().addHandler(ui_log)
        await manager.start_system()
        web = WebServer(manager)
        async with web.running():
            assert manager.system is not None
            player = manager.system.game.web
            assert player is not None
            overlay = manager.system.overlay
            # The services bind them while starting; there is no event to wait for.
            while player.bound_port is None or overlay.bound_port is None:  # noqa: ASYNC110
                await asyncio.sleep(0.05)
            # The player page at localhost, like the links to it: a login belongs to one host name.
            urls = (
                f"http://127.0.0.1:{web.bound_port}",
                f"http://localhost:{player.bound_port}",
                f"http://127.0.0.1:{overlay.bound_port}",
            )
            running.append(
                _Running(asyncio.get_running_loop(), stop, LiveSystem(*urls, config=config))
            )
            ready.set()
            await stop.wait()
        await manager.stop_system()
        logging.getLogger().removeHandler(ui_log)

    def run() -> None:
        try:
            asyncio.run(main())
        except BaseException as error:
            failed.append(error)
            ready.set()

    thread = threading.Thread(target=run, name="live-system", daemon=True)
    thread.start()
    assert ready.wait(TIMEOUT_S), "the system didn't start"
    if failed:
        raise AssertionError("the system didn't start") from failed[0]
    [run_state] = running
    yield run_state.system
    run_state.loop.call_soon_threadsafe(run_state.stop.set)
    thread.join(TIMEOUT_S)


# --- manager: guided setup ----------------------------------------------------------------


@pytest.mark.parametrize("live", ["first start"], indirect=True)
def test_the_guided_setup_from_start_to_finish(
    live: LiveSystem, page: Page, fake_obs: Any, fake_twitch: Any
):
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    with (live.config / "twitch.toml").open("a", encoding="utf-8") as file:
        file.write(fake_twitch.config())
    status = page.locator(".setup-step .status")
    alert = page.locator(".setup-step").get_by_role("alert")

    def step(name: str) -> Locator:
        return page.locator(".setup-steps li").filter(has_text=name)

    page.goto(live.manager_url)
    expect(page).to_have_url(f"{live.manager_url}/setup")
    expect(page.get_by_role("heading", name="Connect OBS")).to_be_visible()

    # OBS: a wrong password is explained, the right one connects.
    page.get_by_text("OBS uses another port").click()
    page.get_by_label("Port").fill(str(fake_obs.port))
    page.get_by_label("Server password").fill("wrong")
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(alert).to_contain_text("rejected the password")
    page.get_by_label("Server password").fill("hunter2")
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(status.filter(has_text="Connected to OBS")).to_be_visible()
    expect(step("Connect OBS")).to_have_class("done")
    page.get_by_role("button", name="Next").click()

    # Scenes, picked from the list. A reload keeps the step.
    page.reload()
    expect(status).to_contain_text("isn't active right now")
    page.get_by_role("checkbox", name="Lobby").check()
    page.get_by_role("button", name="Save scenes").click()
    expect(status).to_contain_text("The game is active")
    page.get_by_role("button", name="Next").click()

    page.get_by_role("button", name="Add to OBS").click()
    expect(page.get_by_text("The overlay was added to Lobby.")).to_be_visible()
    [created] = fake_obs.created
    overlay = page.context.new_page()  # what OBS would open
    overlay.goto(created["inputSettings"]["url"])
    expect(step("Add the overlay")).to_have_class("done")
    page.get_by_role("button", name="Next").click()

    guide = page.locator(".form-guide")
    expect(guide).to_contain_text("http://localhost:")
    expect(guide).to_contain_text("/login/callback")
    page.get_by_label("Client ID").fill("my app")
    expect(page.get_by_text("doesn't look like a client ID")).to_be_visible()
    expect(page.get_by_role("button", name="Use this application")).to_be_disabled()
    page.get_by_label("Client ID").fill(" myapp ")
    page.get_by_role("button", name="Use this application").click()
    expect(page.locator(".code")).to_have_text("ABCD1234")
    fake_twitch.broadcaster_type = ""
    fake_twitch.confirmed = True
    expect(page.get_by_text("Signed in as Streamer")).to_be_visible()
    expect(page.get_by_text("only to Affiliates and Partners")).to_be_visible()
    page.get_by_role("button", name="Next").click()

    # Restarting for Twitch closed the overlay's server for a moment, on another port here.
    port = int(page.evaluate("fetch('/api/state').then(r => r.json())")["web_uis"][0]["url"][17:-1])
    overlay.goto(f"http://127.0.0.1:{port}/")
    page.get_by_role("button", name="Play a test").click()
    expect(overlay.get_by_text("It works!")).to_be_visible()
    page.get_by_role("button", name="Finish setup").click()
    expect(page).to_have_url(f"{live.manager_url}/")
    page.reload()
    expect(page.locator('tr[data-service="game"]')).to_be_visible()
    expect(page).to_have_url(f"{live.manager_url}/")
    assert errors == []


@pytest.mark.parametrize("live", ["first start"], indirect=True)
def test_the_guided_setup_can_be_skipped_and_opened_again(live: LiveSystem, page: Page):
    page.goto(live.manager_url)
    for _ in range(4):
        page.get_by_role("button", name="Skip this step").click()
    expect(page.get_by_role("button", name="Play a test")).to_be_disabled()
    page.get_by_role("button", name="Back").click()
    page.get_by_role("button", name="Don't show again").click()
    expect(page).to_have_url(f"{live.manager_url}/")

    page.get_by_role("link", name="Settings").click()
    page.get_by_role("link", name="Guided setup").click()
    page.get_by_role("button", name="Choose scenes").click()
    page.get_by_role("button", name="Always active").click()
    expect(page.locator(".setup-step .status")).to_contain_text("The game is active")
    assert 'fallback = "lobby"' in (live.config / "scenarios.toml").read_text(encoding="utf-8")


@pytest.mark.parametrize("live", ["first start"], indirect=True)
def test_a_confidential_twitch_application_is_explained(
    live: LiveSystem, page: Page, fake_twitch: Any
):
    with (live.config / "twitch.toml").open("a", encoding="utf-8") as file:
        file.write(fake_twitch.config())
    fake_twitch.confidential = fake_twitch.confirmed = True
    page.goto(f"{live.manager_url}/setup#twitch")
    page.get_by_label("Client ID").fill("myapp")
    page.get_by_role("button", name="Use this application").click()
    expect(page.get_by_role("alert").first).to_contain_text("wrong client type")
    expect(page.get_by_role("link", name="Open the registration form")).to_be_visible()


def test_the_internet_setup(
    live: LiveSystem, page: Page, fake_twitch: Any, monkeypatch: pytest.MonkeyPatch
):
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    (live.config / "web.toml").write_text("port = 0\n", encoding="utf-8")
    with (live.config / "twitch.toml").open("a", encoding="utf-8") as file:
        file.write(f'enabled = false\nclient_id = "myapp"\n{fake_twitch.config()}')
    fake_twitch.client_id, fake_twitch.confirmed = "myapp", True
    public = "https://game.example.com"
    connected = False

    def player_url() -> str:
        uis = page.evaluate("fetch('/api/state').then(r => r.json())")["web_uis"]
        return next(ui["url"] for ui in uis if ui["name"] == "Player page")

    class Tunnel(httpx2.AsyncHTTPTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if not connected:
                return httpx2.Response(530, text="error code: 1033")
            request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=port)
            return await super().handle_async_request(request)

    monkeypatch.setattr(internet, "new_client", lambda: httpx2.AsyncClient(transport=Tunnel()))

    def step(name: str) -> Locator:
        return page.locator(".setup-steps li").filter(has_text=name)

    page.goto(f"{live.manager_url}/settings")
    page.get_by_role("link", name="Player page on the internet").click()
    expect(page).to_have_url(f"{live.manager_url}/setup/internet")
    expect(page.get_by_text("Do you get email at this domain?")).to_be_visible()
    page.get_by_role("radio", name="I have no domain").check()
    expect(page.get_by_text("tailscale funnel --bg")).to_be_visible()
    page.reload()
    expect(page.get_by_role("radio", name="I have no domain")).to_be_checked()
    page.get_by_role("radio", name="I have a domain").check()

    step("Enter the address").get_by_role("button").click()
    page.get_by_label("Address").fill("http://game.example.com")
    page.get_by_role("button", name="Use this address").click()
    expect(page.locator(".setup-step").get_by_role("alert")).to_contain_text("https://")
    page.get_by_label("Address").fill("game.example.com")
    page.get_by_role("button", name="Use this address").click()
    expect(step("Enter the address")).to_have_class("done")
    page.get_by_role("button", name="Next").click()
    expect(page.locator(".copy").filter(has_text=f"{public}/login/callback")).to_be_visible()

    step("Check it").get_by_role("button").click()
    expect(page.get_by_text("the tunnel isn't connected")).to_be_visible()
    port = httpx2.URL(player_url()).port
    connected = True
    page.get_by_role("button", name="Check again").click()
    expect(page.get_by_text(f"{public} leads to this game.")).to_be_visible()
    expect(page.get_by_text("Closed. You reach it on this computer only.")).to_be_visible()
    expect(step("Set up the tunnel")).to_have_class("done")
    expect(step("Check it")).not_to_have_class("done")

    # A viewer logs in at the public address; Host is what the tunnel passes on.
    with httpx2.Client(base_url=player_url(), headers={"Host": "game.example.com"}) as viewer:
        start = viewer.get("/login/twitch")
        state = httpx2.URL(start.headers["location"]).params["state"]
        cookie = start.headers["set-cookie"].split(";")[0]
        answer = {"code": "c", "state": state}
        done = viewer.get("/login/callback", params=answer, headers={"Cookie": cookie})
        assert done.headers["location"] == "/"
    expect(page.get_by_text("Streamer logged in there.")).to_be_visible()
    expect(step("Check it")).to_have_class("done")

    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Take it offline").click()
    expect(page.get_by_text("isn't on the internet yet")).to_be_visible()
    assert "public_url" not in (live.config / "web.toml").read_text(encoding="utf-8")
    assert errors == []


# --- manager: dashboard ------------------------------------------------------------------


def test_dashboard_shows_services_and_live_events(live: LiveSystem, page: Page):
    page.goto(live.manager_url)
    expect(page).to_have_title("Dashboard · tgame manager")
    overlay = page.locator('tr[data-service="overlay"]')
    expect(overlay.locator(".pill")).to_have_text("running")
    expect(page.locator('tr[data-service="game"] .pill')).to_have_text("running")
    expect(page.locator("#events li").filter(has_text="ScenarioChanged").first).to_be_visible()
    expect(page.locator(".link-dot.up")).to_be_visible()

    overlay.get_by_role("button", name="Stop").click()
    expect(overlay.locator(".pill")).to_have_text("stopped")
    expect(page.locator("#system-status")).to_have_text("partly running")
    overlay.get_by_role("button", name="Start").click()
    expect(overlay.locator(".pill")).to_have_text("running")

    page.get_by_role("button", name="Log").click()
    warning = page.locator("#log li").filter(has_text="dev login is on").first
    expect(warning).to_be_visible()
    page.locator("#log").locator("xpath=..").get_by_role("combobox").select_option("40")
    expect(warning).to_be_hidden()


def test_navigation_without_reloading_and_unknown_pages(live: LiveSystem, page: Page):
    page.goto(live.manager_url)
    page.evaluate("window.stayed = true")
    page.get_by_role("link", name="Settings").click()
    expect(page).to_have_url(f"{live.manager_url}/settings")
    expect(page.get_by_role("button", name="OBS")).to_be_visible()
    assert page.evaluate("window.stayed") is True, "a page switch, not a new page load"

    page.go_back()
    expect(page.locator('tr[data-service="game"]')).to_be_visible()

    page.goto(f"{live.manager_url}/nowhere")
    expect(page.get_by_text("There is no page at")).to_be_visible()


# --- manager: settings -------------------------------------------------------------------


def port_field(page: Page) -> Locator:
    return page.locator(".field[data-path='[\"port\"]'] input")


def test_settings_edit_save_errors_and_revert(live: LiveSystem, page: Page):
    page.goto(f"{live.manager_url}/settings#obs")  # deep link to a section
    save = page.get_by_role("button", name="Save")
    revert = page.get_by_role("button", name="Revert")
    expect(port_field(page)).to_have_value("4455")
    expect(save).to_be_disabled()

    port_field(page).fill("4456")
    expect(save).to_be_enabled()
    port_field(page).fill("4455")
    expect(save).to_be_disabled()  # back to what was loaded: nothing to save

    port_field(page).fill("99999")
    save.click()
    field = page.locator(".field[data-path='[\"port\"]']")
    expect(field).to_have_class("field invalid")
    expect(field.locator(".field-error")).to_contain_text("less than or equal to 65535")

    revert.click()
    expect(port_field(page)).to_have_value("4455")
    expect(save).to_be_disabled()
    expect(revert).to_be_disabled()

    port_field(page).fill("4456")
    save.click()
    expect(page.get_by_text("Saved 1 change.")).to_be_visible()
    expect(page.get_by_text("Restart the system to apply them")).to_be_visible()
    assert "port = 4456" in (live.config / "obs.toml").read_text(encoding="utf-8")


def test_leaving_with_unsaved_changes_asks_first(live: LiveSystem, page: Page):
    page.goto(f"{live.manager_url}/settings#obs")
    port_field(page).fill("4457")
    answers = iter([False, True])
    questions: list[str] = []

    def answer(dialog: Dialog) -> None:
        questions.append(dialog.message)
        if next(answers):
            dialog.accept()
        else:
            dialog.dismiss()

    page.on("dialog", answer)
    page.get_by_role("link", name="Dashboard").click()
    expect(page).to_have_url(f"{live.manager_url}/settings#obs")
    page.get_by_role("link", name="Dashboard").click()
    expect(page).to_have_url(f"{live.manager_url}/")
    assert questions == ["Discard your unsaved changes to OBS?"] * 2


def test_every_settings_section_renders(live: LiveSystem, page: Page):
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{live.manager_url}/settings")
    sections = page.locator("#sections button")
    expect(sections.first).to_be_visible()
    for index in range(sections.count()):
        button = sections.nth(index)
        button.click()
        expect(page.locator(".section-head h3")).to_have_text(button.inner_text())
        expect(page.locator(".schema-form .field").first).to_be_visible()
        expect(page.get_by_role("button", name="Save")).to_be_disabled()
    assert errors == []


def import_file(page: Page, text: str, mode: str, button: str) -> None:
    form = page.locator(".import-form")
    form.get_by_label("Settings file").set_input_files(
        files=[{"name": "export.toml", "mimeType": "text/plain", "buffer": text.encode()}]
    )
    form.locator(f"input[value='{mode}']").check()
    form.get_by_role("button", name=button).click()


def test_settings_export_and_import_into_the_form(live: LiveSystem, page: Page):
    page.goto(f"{live.manager_url}/settings#obs")
    expect(port_field(page)).to_have_value("4455")
    page.get_by_text("Export", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Only my changes").click()
    assert download.value.suggested_filename == "obs.toml"
    exported = Path(download.value.path()).read_text(encoding="utf-8")
    assert 'section = "obs"' in exported
    assert "port = 4455" in exported

    page.get_by_role("button", name="Import…").click()
    import_file(page, exported.replace("4455", "4460"), "add", "Load into form")
    expect(page.get_by_text("The file changes nothing here.")).to_be_visible()

    page.get_by_role("button", name="Import…").click()
    import_file(page, exported.replace("4455", "4460"), "override", "Load into form")
    expect(port_field(page)).to_have_value("4460")
    expect(page.get_by_text("Loaded 1 change into the form")).to_be_visible()
    assert "4460" not in (live.config / "obs.toml").read_text(encoding="utf-8")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved 1 change.")).to_be_visible()
    assert "port = 4460" in (live.config / "obs.toml").read_text(encoding="utf-8")

    page.get_by_role("button", name="Import…").click()
    import_file(page, 'tgame_export = { section = "web" }\n', "add", "Load into form")
    expect(page.locator(".import-form .result.bad")).to_contain_text("not 'obs'")

    import_file(page, "port = 4470\n", "replace", "Load into form")
    expect(page.get_by_text("Saving writes a new")).to_be_visible()
    expect(page.locator(".warning-list")).to_contain_text("no tgame_export table")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved 2 changes.")).to_be_visible()  # port, and enabled back
    assert (live.config / "obs.toml").read_text(encoding="utf-8") == "port = 4470\n"


def test_settings_export_and_import_all_pages(live: LiveSystem, page: Page):
    page.goto(f"{live.manager_url}/settings")
    page.get_by_role("button", name="All pages: export / import").click()
    page.get_by_text("Export", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Only my changes").click()
    exported = Path(download.value.path()).read_text(encoding="utf-8")
    assert "[obs]" in exported

    import_file(page, exported.replace("port = 4455", "port = 4480"), "override", "Show changes")
    expect(page.locator("#import-changes li")).to_have_text(["OBS: port"])
    page.get_by_role("button", name="Save 1 page").click()
    expect(page.get_by_text("Saved changes to 1 page.")).to_be_visible()
    assert "port = 4480" in (live.config / "obs.toml").read_text(encoding="utf-8")


# --- player page ---------------------------------------------------------------------------


def test_player_page_dev_login_and_cards_page(live: LiveSystem, page: Page):
    page.goto(live.player_url)
    page.get_by_placeholder("Viewer name").fill("tester")
    page.get_by_role("button", name="Log in").click()
    expect(page.locator(".who")).to_have_text("tester")

    page.goto(f"{live.player_url}/f/cards/")
    # A new player only has the default character, so there is no character choice yet.
    expect(page).to_have_url(re.compile(r"/f/cards/loadout/demo%2Fgunslinger$"))
    expect(page.get_by_role("heading", name="Gunslinger")).to_be_visible()
    expect(page.get_by_role("navigation", name="Characters")).to_have_count(0)
    page.reload()  # the server answers the address with the same page
    expect(page.get_by_role("heading", name="Gunslinger")).to_be_visible()


def log_in(live: LiveSystem, page: Page) -> None:
    page.goto(live.player_url)
    page.get_by_placeholder("Viewer name").fill("tester")
    page.get_by_role("button", name="Log in").click()
    expect(page.locator(".who")).to_have_text("tester")


def open_catalog(live: LiveSystem, page: Page) -> None:
    page.goto(f"{live.player_url}/admin")
    page.get_by_role("link", name="Card catalog").click()


def collection_file(live: LiveSystem, collection: str) -> str:
    folder = live.config.parent / "data" / "cards" / "collections" / collection
    return (folder / "collection.toml").read_text(encoding="utf-8")


def test_the_card_catalog_edits_a_passive(live: LiveSystem, page: Page):
    log_in(live, page)
    open_catalog(live, page)

    page.get_by_role("button", name="Pocket Pistol").click()
    page.get_by_role("button", name="Add a passive").click()
    page.get_by_label("Passive name").fill("Quick Draw")
    page.get_by_label("Passive text").fill("Hits make it stronger.")
    page.get_by_role("button", name="Save").click()
    # The editor starts afresh with the saved cards; only then does this notice appear. (The
    # "Saved." message before it may be gone too quickly to see.)
    not_running = page.get_by_text("Saved changes aren't running yet")
    expect(not_running).to_be_visible()
    assert 'name = "Quick Draw"' in collection_file(live, "demo")

    page.get_by_role("button", name="Pocket Pistol").click()
    expect(page.get_by_label("Passive name")).to_have_value("Quick Draw")
    page.get_by_role("button", name="Remove", exact=True).click()
    page.get_by_role("button", name="Save").click()
    expect(not_running).to_have_count(0)  # saved: the same cards as the running ones again
    assert "Quick Draw" not in collection_file(live, "demo")


def test_the_card_catalog_edits_packs_rarities_and_credits(live: LiveSystem, page: Page):
    log_in(live, page)
    open_catalog(live, page)
    page.get_by_role("tab", name="Packs, rarities and credits").click()
    form = page.locator(".schema-form")

    page.get_by_title("Move Common right").click()
    form.locator("[data-path='[\"author\"]'] input").fill("Ann")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved changes aren't running yet")).to_be_visible()
    saved = tomllib.loads(collection_file(live, "demo"))
    assert saved["author"] == "Ann"
    assert list(saved["rarities"]) == ["uncommon", "common", "rare", "epic"]

    # A pack nobody could open is refused, with the reason.
    pack = form.locator("details[data-path='[\"packs\",0]']")
    if pack.get_attribute("open") is None:
        pack.locator("summary").first.click(position={"x": 5, "y": 5})
    amounts = pack.locator('[data-path^=\'["packs",0,"amounts",\'] input[type=number]')
    amounts.first.fill("-1")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("weights must not be negative").first).to_be_visible()
    assert tomllib.loads(collection_file(live, "demo")) == saved


def test_a_collection_is_exported_imported_and_removed(live: LiveSystem, page: Page):
    log_in(live, page)
    open_catalog(live, page)
    status = page.get_by_role("status")

    # An uploaded image shows on the card.
    pixel = b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    page.get_by_role("button", name="Pocket Pistol").click()
    page.get_by_label("Upload: Image").set_input_files(
        {"name": "Pistol.png", "mimeType": "image/png", "buffer": pixel}
    )
    preview = page.locator(".fields img.preview")
    expect(preview).to_have_attribute("src", re.compile(r"/demo/images/pistol\.png$"))
    assert preview.evaluate("image => image.decode().then(() => image.naturalWidth)") == 1
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.get_by_text("Saved changes aren't running yet")).to_be_visible()

    # The demo has no credits: the page says so before the download.
    page.get_by_role("button", name="Export", exact=True).click()
    expect(page.get_by_text("No license")).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download anyway").click()
    file = live.config.parent / "demo.zip"
    download.value.save_as(file)

    page.get_by_text("Import a collection").click()
    page.get_by_label("Collection file").set_input_files(file)
    shown = page.get_by_role("region", name="Import preview")
    expect(shown.get_by_text("You already have a collection demo")).to_be_visible()
    expect(shown.get_by_text("The cards are the same.")).to_be_visible()
    shown.get_by_label("Other id").fill("copy")
    shown.get_by_role("button", name="Use this id instead").click()
    expect(shown.locator("img.preview")).to_have_count(1)
    shown.get_by_role("button", name="Install as copy").click()
    expect(status).to_contain_text("was installed")
    settings = live.config / "features" / "cards.toml"
    assert tomllib.loads(settings.read_text("utf-8"))["settings"]["collections"] == ["demo", "copy"]

    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Disable", exact=True).click()
    expect(page.get_by_text("Not enabled: its cards")).to_be_visible()
    assert tomllib.loads(settings.read_text("utf-8"))["settings"]["collections"] == ["demo"]

    messages: list[str] = []

    def accept(dialog: Dialog) -> None:
        messages.append(dialog.message)
        dialog.accept()

    page.once("dialog", accept)
    page.get_by_role("button", name="Remove collection").click()
    expect(status).to_contain_text("was removed")
    assert "not deleted" in messages[0]
    collections = live.config.parent / "data" / "cards" / "collections"
    assert [folder.name for folder in collections.iterdir()] == ["demo"]


@pytest.mark.parametrize("live", ["no cards"], indirect=True)
def test_from_no_cards_to_a_playable_collection(live: LiveSystem, page: Page):
    log_in(live, page)
    open_catalog(live, page)
    expect(page.get_by_text("Nobody can play yet")).to_be_visible()
    page.goto(f"{live.player_url}/f/cards/")
    expect(page.get_by_text("The card game isn't set up yet.")).to_be_visible()

    open_catalog(live, page)
    page.get_by_text("New collection").click()
    page.get_by_label("Collection name").fill("My cards")
    page.get_by_label("Collection id").fill("mine")
    page.get_by_role("button", name="Create").click()
    expect(page.get_by_role("heading", name="My cards")).to_be_visible()
    page.locator(".catalog select").last.select_option("character")
    page.locator(".fields input").nth(1).fill("Rookie")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved changes aren't running yet")).to_be_visible()

    page.goto(live.manager_url)
    link = page.get_by_role("link", name="Open Player page")
    before = link.get_attribute("href") or ""
    page.get_by_role("button", name="Restart").first.click()
    # Restarted once the link has a new port. It is 0 until the server has bound one, and an
    # open page only hears of that with the next update.
    player_url = before
    deadline = time.monotonic() + TIMEOUT_S
    while player_url == before or ":0/" in player_url:
        assert time.monotonic() < deadline, "the system didn't restart"
        page.wait_for_timeout(100)
        page.reload()
        player_url = link.get_attribute("href") or before
    page.goto(f"{player_url}f/cards/")
    expect(page.get_by_role("heading", name="Rookie")).to_be_visible()


def test_dashboard_offers_links_to_other_web_uis(live: LiveSystem, page: Page):
    page.goto(live.manager_url)
    overlay = page.get_by_role("link", name="Open Overlay")
    player = page.get_by_role("link", name="Open Player page")
    expect(overlay).to_be_visible()
    expect(player).to_be_visible()
    expect(overlay).to_have_attribute("href", re.compile(r"http://localhost:\d+/$"))
    expect(player).to_have_attribute("href", re.compile(r"http://localhost:\d+/$"))


def test_replay_settings_are_tried_on_the_overlay_and_saved(live: LiveSystem, page: Page):
    overlay = page.context.new_page()
    problems: list[str] = []
    overlay.on("pageerror", lambda error: problems.append(str(error)))
    overlay.on("console", lambda msg: problems.append(msg.text) if msg.type == "error" else None)
    with overlay.expect_websocket() as socket:
        overlay.goto(live.overlay_url)
    assert socket.value.url.endswith("/ws")

    def field(path: str) -> Locator:
        return page.locator(f".field[data-path='{path}']")

    log_in(live, page)
    page.goto(f"{live.player_url}/admin")
    page.get_by_role("link", name="Simulators").click()
    page.get_by_role("link", name="Duel replay").click()
    page.get_by_text("Replay settings").click()
    field('["usual_rate"]').get_by_role("combobox").select_option('"lasting"')
    play = page.get_by_role("button", name="Play on overlay").last
    save = page.get_by_role("button", name="Save for real duels")
    config = live.config / "features" / "cards.toml"

    left = page.locator(".side").first
    left.get_by_role("button", name="Add random fighter").click()
    expect(left.locator(".contender")).to_have_count(2)
    page.get_by_role("button", name="Randomize everyone").click()
    expect(page.locator(".contender").filter(has_text="No cards")).to_have_count(0)

    play.click()
    duel = overlay.locator(".duel")
    expect(duel).to_have_attribute("data-layout", "compact")
    expect(duel.locator(".duel-name")).to_have_text(["Fighter 1", "Fighter 3", "Fighter 2"])
    # Scaled to the size of the page, whatever it is.
    box, size = duel.locator(".duel-scene").bounding_box(), overlay.viewport_size
    assert box is not None
    assert size is not None
    screen = min(size["width"] / 1920, size["height"] / 1080)
    assert box["width"] == pytest.approx(1300 * screen, abs=1)  # pyright: ignore[reportUnknownMemberType]
    assert "usual_rate" not in config.read_text(encoding="utf-8"), "only tried out"

    field('["speed"]').get_by_role("spinbutton").fill("0")
    save.click()
    expect(field('["speed"]').locator(".field-error")).to_contain_text("greater than 0")
    field('["speed"]').get_by_role("spinbutton").fill("1")
    save.click()
    expect(page.get_by_text("Real duels use it after a restart")).to_be_visible()
    assert 'usual_rate = "lasting"' in config.read_text(encoding="utf-8")
    assert problems == []
