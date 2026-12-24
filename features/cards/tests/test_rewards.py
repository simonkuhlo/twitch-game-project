"""The rewards of packs: their API, and editing one on the pack's page in a real browser."""

import asyncio
import logging
import os
import threading
from collections.abc import AsyncGenerator, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, expect, sync_playwright
from pydantic import JsonValue, ValidationError
from starlette.middleware.base import RequestResponseEndpoint

import tg_feature_cards
from tg_contracts import (
    ChannelPointTrigger,
    ChatCommandTrigger,
    FeatureSettingsReported,
    FeatureSettingsSaved,
    TriggerSpec,
    Viewer,
)
from tg_feature_cards import CardsSettings, feature, store
from tg_feature_cards.collections.api import collections_router
from tg_feature_cards.collections.library import CollectionLibrary, load_enabled
from tg_feature_cards.collections.rewards import NewReward, suggested
from tg_feature_cards.domain import Collection
from tg_runtime import (
    Admin,
    ConfigStore,
    EmbeddedServer,
    FeatureStorage,
    LoadedFeature,
    NoReplyError,
)
from tg_runtime.webserver import mount_kit

PAGES = Path(tg_feature_cards.__file__).parent / "pages"
URL = "/f/cards/api/admin/collections/a"
CONFIG = """
[settings]
collections = ["a"]

[[actions.open_pack.triggers]]
kind = "channel_points"
title = "Open Starter"
cost = 100
requires_input = true
args = { pack = "a/starter", note = "keep" }

[[actions.open_pack.triggers]]
kind = "chat_command"
command = "free"
args = { pack = "a/free" }
"""


def pack(pack_id: str, name: str) -> dict[str, Any]:
    return {"id": pack_id, "name": name, "amounts": {"1": 1}, "rarities": {"common": 1}}


COLLECTION = Collection.model_validate(
    {
        "name": "Test",
        "rarities": {"common": {"name": "Common", "color": "#111111"}},
        "cards": [
            {
                "id": "hero",
                "name": "Hero",
                "kind": "character",
                "rarity": "common",
                "stats": {"max_health": 9, "accuracy": 80, "crit_chance": 1, "action_rate": 1},
                "slots": [{"id": "all", "name": "All", "amount": 1}],
            }
        ],
        "packs": [pack("starter", "Starter"), pack("free", "Free"), pack("rare", "Rare")],
    }
)


class FakeManager:
    """Stands in for the manager: keeps settings and triggers, with a version."""

    def __init__(self, loaded: LoadedFeature[CardsSettings]) -> None:
        self.settings: dict[str, JsonValue] = loaded.settings.model_dump(mode="json")
        self.triggers = {name: a.triggers for name, a in loaded.config.actions.items()}
        self.version = 1
        self.locked = False
        self.present = True
        self.refuses = False

    @property
    def open_pack(self) -> tuple[TriggerSpec, ...]:
        return self.triggers["open_pack"]

    async def read_settings(self) -> FeatureSettingsReported:
        if not self.present:
            raise NoReplyError("nobody")
        return FeatureSettingsReported(
            request_id=uuid4(),
            feature="cards",
            settings=self.settings,
            version=str(self.version),
            triggers=self.triggers,
            locked_triggers=("open_pack",) if self.locked else (),
        )

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved:
        self.settings = dict(settings)
        return self._saved()

    async def save_triggers(
        self, action: str, triggers: Sequence[TriggerSpec], *, version: str
    ) -> FeatureSettingsSaved:
        assert version == str(self.version)
        if self.refuses:
            return FeatureSettingsSaved(
                request_id=uuid4(), feature="cards", outcome="invalid", message="no way"
            )
        self.triggers = {**self.triggers, action: tuple(triggers)}
        return self._saved()

    def _saved(self) -> FeatureSettingsSaved:
        self.version += 1
        return FeatureSettingsSaved(request_id=uuid4(), feature="cards", outcome="saved")


@pytest.fixture
def library(tmp_path: Path) -> CollectionLibrary:
    library = CollectionLibrary(tmp_path / "data" / "cards")
    library.save("a", COLLECTION)
    return library


@pytest.fixture
def loaded(tmp_path: Path, library: CollectionLibrary) -> LoadedFeature[CardsSettings]:
    file = tmp_path / "config" / "features" / "cards.toml"
    file.parent.mkdir(parents=True)
    file.write_text(CONFIG, encoding="utf-8")
    return feature.load(ConfigStore(tmp_path / "config", environ={}), data_dir=tmp_path / "data")


@pytest.fixture
def manager(loaded: LoadedFeature[CardsSettings]) -> FakeManager:
    return FakeManager(loaded)


def make_app(
    loaded: LoadedFeature[CardsSettings],
    library: CollectionLibrary,
    manager: FakeManager,
    storage: FeatureStorage,
) -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request.state.viewer = Viewer(id="9", login="boss", display_name="Boss")
        request.state.admin = Admin(login=request.state.viewer.login, viewer=request.state.viewer)
        return await call_next(request)

    router = collections_router(
        library,
        loaded.settings,
        loaded.triggers("open_pack"),
        load_enabled(library, loaded.settings.collections),
        storage,
        manager,
        set_up=True,
        ready=True,
    )
    app.include_router(router, prefix="/f/cards/api/admin")
    return app


@pytest.fixture
async def client(
    tmp_path: Path,
    loaded: LoadedFeature[CardsSettings],
    library: CollectionLibrary,
    manager: FakeManager,
) -> AsyncGenerator[httpx2.AsyncClient]:
    storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
    transport = httpx2.ASGITransport(app=make_app(loaded, library, manager, storage))
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await storage.close()


def reward(title: str, cost: int = 50, **more: Any) -> dict[str, Any]:
    return {"title": title, "cost": cost, **more}


async def put(client: httpx2.AsyncClient, version: int = 1, **rewards: Any) -> dict[str, Any]:
    body = {
        "rewards": {f"a/{key}": value for key, value in rewards.items()},
        "version": str(version),
    }
    answer = await client.put(f"{URL}/rewards", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


# --- The API ---------------------------------------------------------------------------------


async def test_every_pack_is_listed_with_what_opens_it(client: httpx2.AsyncClient):
    data = (await client.get(f"{URL}/rewards")).json()
    starter, free, rare = data["packs"]
    assert (starter["id"], starter["name"]) == ("a/starter", "Starter")
    assert (starter["reward"]["title"], starter["reward"]["cost"]) == ("Open Starter", 100)
    assert starter["others"] == []
    assert (free["reward"], free["others"]) == (None, ["the command !free"])
    assert (rare["reward"], rare["others"]) == (None, [])
    assert (rare["suggested"]["title"], rare["suggested"]["cost"]) == ("Open Rare", 300)
    assert (data["locked"], data["restart_needed"]) == (False, False)
    assert (data["title_limit"], data["prompt_limit"]) == (45, 200)


async def test_saving_changes_only_the_given_packs(
    client: httpx2.AsyncClient, manager: FakeManager
):
    before = manager.open_pack
    saved = await put(
        client,
        starter=reward("Starter!", 70, cooldown_seconds=30),
        rare=reward("Rare one", background_color="#FF0000"),
    )
    assert saved["outcome"] == "saved"
    starter, free, rare = manager.open_pack
    assert starter == ChannelPointTrigger(
        title="Starter!",
        cost=70,
        cooldown_seconds=30,
        requires_input=True,
        args={"pack": "a/starter", "note": "keep"},
    ), "what the page doesn't edit is kept"
    assert free == before[1]
    assert rare == ChannelPointTrigger(
        title="Rare one", cost=50, background_color="#FF0000", args={"pack": "a/rare"}
    )
    assert (await client.get(f"{URL}/rewards")).json()["restart_needed"] is True

    await put(client, version=2, starter=None, rare=None)
    assert manager.open_pack == (before[1],)


async def test_invalid_rewards_say_which_pack_and_field(
    client: httpx2.AsyncClient, manager: FakeManager
):
    before = manager.open_pack
    refused = await put(client, rare=reward("x" * 46, 0), free=reward("OPEN STARTER"))
    assert refused["outcome"] == "invalid"
    assert [p["path"] for p in refused["problems"]] == [
        ["a/rare", "title"],
        ["a/rare", "cost"],
        ["a/free", "title"],
    ]
    # Another action's reward counts too.
    manager.triggers["duel"] = (ChannelPointTrigger(title="Fight", cost=1),)
    assert (await put(client, rare=reward("fight")))["problems"][0]["path"] == ["a/rare", "title"]
    assert manager.open_pack == before


async def test_two_packs_can_swap_their_titles(client: httpx2.AsyncClient):
    await put(client, rare=reward("Open Rare"))
    swapped = await put(client, version=2, rare=reward("Open Starter"), starter=reward("Open Rare"))
    assert swapped["outcome"] == "saved"


async def test_what_can_not_be_saved(client: httpx2.AsyncClient, manager: FakeManager):
    assert (await put(client, version=7, rare=None))["outcome"] == "stale"
    manager.refuses = True
    assert (await put(client, rare=reward("Rare")))["message"] == "Not saved: no way"

    async def status(collection: str = URL, pack_id: str = "a/rare") -> int:
        body = {"rewards": {pack_id: None}, "version": "1"}
        return (await client.put(f"{collection}/rewards", json=body)).status_code

    assert await status(pack_id="a/nope") == 404
    assert await status(collection=f"{URL}nope") == 404
    manager.locked = True
    assert await status() == 409
    assert (await client.get(f"{URL}/rewards")).json()["locked"] is True
    manager.present = False
    assert await status() == 503


async def test_a_pack_can_be_deleted_once_its_reward_is_off(client: httpx2.AsyncClient):
    async def delete_starter() -> dict[str, Any]:
        version = (await client.get(URL)).json()["versions"]["packs"]["starter"]
        answer = await client.delete(f"{URL}/packs/starter", params={"version": version})
        return answer.json()

    refused = await delete_starter()
    assert refused["outcome"] == "invalid"
    assert "the reward 'Open Starter' opens the pack 'a/starter'" in refused["message"]
    assert "Switch off Redeemable on the pack's page first" in refused["message"]
    await put(client, starter=None)
    assert (await delete_starter())["outcome"] == "saved", "without a restart in between"


# --- The rest --------------------------------------------------------------------------------


def test_the_suggestion_fits_twitchs_limits():
    title = suggested(NewReward(title="Open the {pack}"), "x" * 60).title
    assert len(title) == 45
    with pytest.raises(ValidationError, match="placeholder"):
        NewReward(title="{pakc}")


def test_loading_names_packs_nobody_can_open(
    loaded: LoadedFeature[CardsSettings], caplog: pytest.LogCaptureFixture
):
    assert feature.validate is not None
    with caplog.at_level(logging.INFO):
        feature.validate(loaded)
    [record] = [r for r in caplog.records if "No reward or command" in r.message]
    assert record.levelno == logging.INFO
    assert "these packs: a/rare. " in record.message


# --- The page --------------------------------------------------------------------------------

# Stands in for the game host's files (features don't import services).
PLAYER_JS = 'export * from "/static/common/kit.js";'
INDEX = """<!doctype html><div id="app" class="admin-content"></div><script type="module">
import { html, render, useRouter } from "/static/common/kit.js";
import { AdminPage } from "/f/cards/catalog.js";
const App = () => { useRouter("/admin"); return html`<${AdminPage} base="/admin/catalog" />`; };
render(html`<${App} />`, document.getElementById("app"));
</script>"""


@pytest.fixture
def catalog_url(
    tmp_path: Path,
    loaded: LoadedFeature[CardsSettings],
    library: CollectionLibrary,
    manager: FakeManager,
) -> Iterator[str]:
    """The Card catalog page on a free port, in its own thread."""
    ports: list[int] = []
    ready, stop = threading.Event(), threading.Event()

    async def serve() -> None:
        storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
        app = make_app(loaded, library, manager, storage)

        @app.get("/admin/{path:path}")
        async def index() -> Response:  # pyright: ignore[reportUnusedFunction]
            return Response(INDEX, media_type="text/html")

        @app.get("/static/player.js")
        async def player_js() -> Response:  # pyright: ignore[reportUnusedFunction]
            return Response(PLAYER_JS, media_type="text/javascript")

        mount_kit(app)
        app.mount("/f/cards", StaticFiles(directory=PAGES))
        async with EmbeddedServer(app, host="127.0.0.1", port=0, graceful_timeout=1) as server:
            assert server.port is not None
            ports.append(server.port)
            ready.set()
            await asyncio.to_thread(stop.wait)
        await storage.close()

    thread = threading.Thread(target=lambda: asyncio.run(serve()))
    thread.start()
    try:
        assert ready.wait(10)
        yield f"http://127.0.0.1:{ports[0]}/admin/catalog"
    finally:
        stop.set()
        thread.join(10)


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error) and not os.environ.get("CI"):
                pytest.skip("run `uv run playwright install chromium` once")
            raise
        yield browser.new_page()
        browser.close()


@pytest.mark.browser
def test_making_a_pack_redeemable(catalog_url: str, page: Page, manager: FakeManager):
    page.goto(f"{catalog_url}/a/packs")
    rows = page.get_by_role("row")
    expect(rows.filter(has_text="Starter")).to_contain_text("100 points")
    expect(rows.filter(has_text="Rare")).to_contain_text("Viewers can't open it")
    page.get_by_role("link", name="Rare").click()
    reward = page.get_by_role("region", name="Reward")
    expect(reward).to_contain_text("Viewers can't open this pack.")
    save = reward.get_by_role("button", name="Save reward")
    expect(save).to_be_disabled()

    reward.get_by_label("Redeemable").check()
    expect(reward.get_by_label("Reward title")).to_have_value("Open Rare")
    reward.get_by_label("Cost").fill("")
    expect(save).to_be_disabled()
    reward.get_by_label("Cost").fill("250")

    # Saving the pack keeps the unsaved reward.
    page.get_by_label("Name", exact=True).fill("Very rare")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.get_by_role("status")).to_have_text("Very rare was saved.")
    expect(reward.get_by_label("Cost")).to_have_value("250")
    # Leaving asks first.
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.get_by_role("link", name="Cards", exact=True).click()
    expect(reward.get_by_label("Cost")).to_have_value("250")

    reward.get_by_label("Reward title").fill("open starter")
    save.click()
    expect(reward).to_contain_text("Another reward has this title already")
    reward.get_by_label("Reward title").fill("Rare!")
    save.click()
    expect(reward.get_by_text("Saved rewards aren't running yet")).to_be_visible()
    expect(save).to_be_disabled()
    assert manager.open_pack[2] == ChannelPointTrigger(
        title="Rare!", cost=250, args={"pack": "a/rare"}
    )


@pytest.mark.browser
def test_a_pack_with_a_reward_is_not_deleted(catalog_url: str, page: Page, manager: FakeManager):
    page.goto(f"{catalog_url}/a/packs/starter")
    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Delete").click()
    expect(page.get_by_role("button", name="Go to its reward")).to_be_visible()

    reward = page.get_by_role("region", name="Reward")
    reward.get_by_label("Redeemable").uncheck()
    reward.get_by_role("button", name="Save reward").click()
    expect(reward.get_by_text("Saved rewards aren't running yet")).to_be_visible()
    page.get_by_role("button", name="Delete").click()
    expect(page.get_by_role("status")).to_have_text("Starter was deleted.")
    expect(page.get_by_role("link", name="Starter")).to_have_count(0)


@pytest.mark.browser
def test_a_change_made_elsewhere_does_not_lose_the_edits(
    catalog_url: str, page: Page, manager: FakeManager
):
    page.goto(f"{catalog_url}/a/packs/starter")
    page.get_by_label("Redeemable").uncheck()
    manager.version += 1
    page.get_by_role("button", name="Save reward").click()
    page.get_by_role("button", name="Load again and keep my changes").click()
    page.get_by_role("button", name="Save reward").click()
    expect(page.get_by_text("Saved rewards aren't running yet")).to_be_visible()
    assert manager.open_pack == (ChatCommandTrigger(command="free", args={"pack": "a/free"}),)
