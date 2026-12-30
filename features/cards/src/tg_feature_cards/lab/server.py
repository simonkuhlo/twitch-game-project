"""The combat lab's page and API, only for this computer."""

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, JsonValue

from tg_feature_cards.combat_overlay.description import ViewName
from tg_feature_cards.combat_overlay.replay import replay_of
from tg_feature_cards.duels.settings import ReplaySettings
from tg_feature_cards.lab.fights import Fight, Kind
from tg_feature_cards.lab.saving import SettingsFile
from tg_feature_cards.settings import CardsGame
from tg_runtime import AssetResolver, ConfigError, harden, mount_kit

PAGE = Path(__file__).parent / "page"
HOST = "127.0.0.1"
VIEWS = "overlays/views"
VIEW_FILE = re.compile(r"[A-Za-z0-9_-]+\.js")
OLD_LOOK = "cues/duel.html"
"""Where an exported look was before looks were settings."""
NO_STORE = {"Cache-Control": "no-store"}


class ShownFight(BaseModel):
    name: str
    kind: Kind


class LabState(BaseModel):
    fights: list[ShownFight]
    views: list[str]
    """The scripts there are, the streamer's own included."""
    used_views: dict[Kind, str]
    """The view the game uses for each kind of fight."""
    replay: ReplaySettings
    """The game's settings, to start with."""
    standard: ReplaySettings
    target: str
    """The file the settings are saved to."""
    old_look: str | None
    """An exported look that isn't used any more."""


class ShownCaption(BaseModel):
    since: float
    until: float
    text: str


class ShownStep(BaseModel):
    state: dict[str, JsonValue]
    """Like the overlay gets it, but always the whole of it."""
    events: list[dict[str, JsonValue]]


class Replay(BaseModel):
    steps: list[ShownStep]
    end: float
    """Seconds, like all times here."""
    over: float
    """When the result comes."""
    captions: list[ShownCaption]


class Shown(BaseModel):
    """What to show: a fight, and the settings to try out."""

    fight: int
    view: ViewName
    replay: ReplaySettings


class Chosen(BaseModel):
    """What to save. ``view`` is for fights of this ``kind``."""

    kind: Kind
    view: ViewName
    replay: ReplaySettings


class Saved(BaseModel):
    path: str
    ignored: bool
    """Something else, like an environment variable, wins over the file."""


def create_lab(
    game: CardsGame,
    fights: Sequence[Fight],
    settings: SettingsFile,
    *,
    assets_dir: Path,
    override_dir: Path,
    served_folders: dict[str, Path],
) -> FastAPI:
    """``assets_dir``: the feature's assets. ``override_dir``: the project's ``assets/`` folder.
    ``served_folders``: the feature's own folders with card images."""
    app = FastAPI(title="Combat lab", docs_url=None, redoc_url=None)
    harden(app, host=HOST, revalidate=("/static/", "/lab/"))
    assets = AssetResolver({"cards": assets_dir}, override_dir, {"cards": served_folders})
    own_assets = override_dir / "cards"

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(PAGE / "index.html", headers=NO_STORE)

    @app.get("/assets/{path:path}", include_in_schema=False)
    async def asset(path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        file = assets.resolve("cards", path)
        if file is None:
            raise HTTPException(404)
        return FileResponse(file, headers=NO_STORE)

    @app.get("/api/lab")
    async def state() -> LabState:  # pyright: ignore[reportUnusedFunction]
        saved = settings.read()
        found = {
            file.stem
            for folder in (assets_dir, own_assets)
            for file in (folder / VIEWS).glob("*.js")
            if VIEW_FILE.fullmatch(file.name)
        }
        old_look = own_assets / OLD_LOOK
        return LabState(
            fights=[ShownFight(name=fight.name, kind=fight.kind) for fight in fights],
            views=sorted(found),
            used_views={
                "duel": saved.duels.replay.view,
                "boss_fight": saved.boss_fight.overlay.view,
            },
            replay=saved.duels.replay,
            standard=ReplaySettings(),
            target=settings.path.as_posix(),
            old_look=old_look.as_posix() if old_look.is_file() else None,
        )

    @app.post("/api/replay")
    def replay(body: Shown) -> Replay:  # pyright: ignore[reportUnusedFunction]
        if not 0 <= body.fight < len(fights):
            raise HTTPException(404)
        fight = fights[body.fight]
        shown = replay_of(
            fight.result,
            fight.sides,
            game,
            body.replay.model_copy(update={"view": body.view}),
            roles=fight.roles,
        )
        more: dict[str, JsonValue] = {"fight": "lab"}
        if fight.kind == "boss_fight":
            more["detailed_fighters"] = game.boss_fight.overlay.detailed_fighters
        start = body.replay.intro_ms / 1000
        scale = body.replay.ms_per_second(fight.result.duration) / 1000
        return Replay(
            steps=[
                ShownStep(
                    state=step.view.model_dump(mode="json", exclude_none=True) | more,
                    events=[event.model_dump(mode="json") for event in step.events],
                )
                for step in shown.steps
            ],
            end=shown.end,
            over=shown.steps[-1].view.time,
            captions=[
                ShownCaption(
                    since=start + scale * caption.start,
                    until=start + scale * caption.until,
                    text=caption.text,
                )
                for caption in fight.captions
            ],
        )

    @app.put("/api/settings")
    def save(body: Chosen) -> Saved:  # pyright: ignore[reportUnusedFunction]
        """Save what was chosen for the game."""
        changes: dict[str, Any] = {}
        replay = body.replay
        if body.kind == "duel":
            replay = replay.model_copy(update={"view": body.view})
        else:
            changes["boss_fight"] = {"overlay": {"view": body.view}}
        changes["duels"] = {"replay": replay.model_dump(mode="json")}
        try:
            settings.write(changes)
            saved = settings.read()
        except (ConfigError, OSError, ValueError) as error:
            raise HTTPException(409, f"The settings can't be saved: {error}") from None
        used = (saved.duels.replay, saved.boss_fight.overlay.view)
        wanted = (replay, used[1] if body.kind == "duel" else body.view)
        return Saved(path=settings.path.as_posix(), ignored=used != wanted)

    mount_kit(app)
    app.mount("/lab", StaticFiles(directory=PAGE), name="lab")
    return app
