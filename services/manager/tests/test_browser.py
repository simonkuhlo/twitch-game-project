"""Smoke tests of the real pages in Chromium: the manager UI and the player page.

A whole system runs in a background thread on free ports, with its own config and data folders
(see the root ``conftest.py``), and with the toys feature.
"""

import re
from pathlib import Path
from typing import Any

import httpx2
import pytest
from playwright.sync_api import Dialog, Locator, Page, expect

from tg_manager import internet
from tg_runtime.testing import RunningSystem, StartSystem

pytestmark = pytest.mark.browser


@pytest.fixture
def live(start_system: StartSystem, request: pytest.FixtureRequest) -> RunningSystem:
    """A running system with the toys; with the parameter ``"first start"``, the guided setup
    wasn't finished yet."""
    return start_system({"toys": ""}, set_up=getattr(request, "param", None) != "first start")


# --- manager: guided setup ----------------------------------------------------------------


@pytest.mark.parametrize("live", ["first start"], indirect=True)
def test_the_guided_setup_from_start_to_finish(
    live: RunningSystem, page: Page, fake_obs: Any, fake_twitch: Any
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
    page.locator("label", has_text="Overlay").locator("select").first.select_option("Toy shelf")
    page.get_by_role("button", name="Add to OBS").click()
    expect(page.get_by_text("“Toy shelf” was added to Lobby.")).to_be_visible()
    assert fake_obs.created[-1]["inputName"] == "Game overlay - Toy shelf"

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

    # The toys need no setup.
    expect(status.filter(has_text="Setup: Toys")).to_contain_text("ready")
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
def test_the_guided_setup_can_be_skipped_and_opened_again(live: RunningSystem, page: Page):
    page.goto(live.manager_url)
    for _ in range(4):
        page.get_by_role("button", name="Skip this step").click()
    page.get_by_role("button", name="Next").click()  # the features are ready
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
    live: RunningSystem, page: Page, fake_twitch: Any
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
    live: RunningSystem, page: Page, fake_twitch: Any, monkeypatch: pytest.MonkeyPatch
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


def test_dashboard_shows_services_and_live_events(live: RunningSystem, page: Page):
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


def test_navigation_without_reloading_and_unknown_pages(live: RunningSystem, page: Page):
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


def test_settings_edit_save_errors_and_revert(live: RunningSystem, page: Page):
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


def test_leaving_with_unsaved_changes_asks_first(live: RunningSystem, page: Page):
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


def test_every_settings_section_renders(live: RunningSystem, page: Page):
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


def test_settings_export_and_import_into_the_form(live: RunningSystem, page: Page):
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


def test_settings_export_and_import_all_pages(live: RunningSystem, page: Page):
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


def test_player_page_dev_login_and_a_features_page(live: RunningSystem, page: Page):
    page.goto(live.player_url)
    page.get_by_placeholder("Viewer name").fill("tester")
    page.get_by_role("button", name="Log in").click()
    expect(page.locator(".who")).to_have_text("tester")

    page.goto(f"{live.player_url}/f/toys/")
    expect(page.get_by_role("heading", name="Toys of tester")).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="Toys of tester")).to_be_visible()


def test_the_admin_area_opens_from_the_dashboard(live: RunningSystem, page: Page):
    page.goto(live.manager_url)
    expect(page.get_by_role("link", name="Open Player page")).to_be_visible()
    expect(page.get_by_text("Not set up yet")).to_have_count(0)
    with page.expect_popup() as popup:
        page.get_by_role("button", name="Open Admin area").click()
    admin = popup.value
    expect(admin.get_by_role("heading", name="Players")).to_be_visible()
    # The start page has no player to show, but leads back.
    admin.goto(live.player_url)
    expect(admin.get_by_role("heading", name="Log in with Twitch")).to_be_visible()
    admin.get_by_role("link", name="Admin", exact=True).click()
    admin.get_by_role("button", name="Log out").click()
    expect(admin.get_by_text("click Open Admin area in the manager")).to_be_visible()


def test_dashboard_offers_links_to_other_web_uis(live: RunningSystem, page: Page):
    page.goto(live.manager_url)
    overlay = page.get_by_role("link", name="Open Overlay")
    player = page.get_by_role("link", name="Open Player page")
    expect(overlay).to_be_visible()
    expect(player).to_be_visible()
    expect(overlay).to_have_attribute("href", re.compile(r"http://localhost:\d+/$"))
    expect(player).to_have_attribute("href", re.compile(r"http://localhost:\d+/$"))


def test_the_dashboard_shows_which_overlays_are_open(live: RunningSystem, page: Page):
    page.goto(live.manager_url)
    expect(page.locator('[data-stage="main"]')).to_contain_text("free")
    shelf = page.locator(".overlay").filter(has_text="Toy shelf")
    expect(shelf).to_contain_text("not open")
    opened = page.context.new_page()
    opened.goto(f"{live.overlay_url}/o/toys/shelf")
    expect(shelf).not_to_contain_text("not open")
    opened.close()
    expect(shelf).to_contain_text("not open")
