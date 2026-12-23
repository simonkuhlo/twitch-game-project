"""The combat lab's page and API, only for this computer."""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, JsonValue

from tg_feature_cards.feature import CardsGame
from tg_feature_cards.lab.fights import Fight
from tg_feature_cards.lab.look import Look, look_of, template_of
from tg_feature_cards.replay import ReplaySettings, replay_data
from tg_runtime import AssetResolver, harden, mount_kit

PAGE = Path(__file__).parent / "page"
HOST = "127.0.0.1"
CUE = "cues/duel.html"
NO_STORE = {"Cache-Control": "no-store"}


class LabState(BaseModel):
    fights: list[str]
    look: Look
    """What the game uses now, to start with; the standard look if the lab can't open it."""
    replay: ReplaySettings
    """The game's settings, to start with."""
    target: str
    """The file *Use in game* writes."""


class ShownCaption(BaseModel):
    at_ms: int
    until_ms: int
    text: str


class Replay(BaseModel):
    data: dict[str, JsonValue]
    """What the overlay would get."""
    duration_ms: int
    captions: list[ShownCaption]


class Template(BaseModel):
    text: str


class Saved(BaseModel):
    path: str


def create_lab(
    game: CardsGame,
    fights: Sequence[Fight],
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
    target = override_dir / "cards" / CUE

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(PAGE / "index.html", headers=NO_STORE)

    @app.get("/assets/{path:path}", include_in_schema=False)
    async def asset(path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        file = assets.resolve("cards", path)
        if file is None:
            raise HTTPException(404)
        return FileResponse(file)

    @app.get("/api/lab")
    async def state() -> LabState:  # pyright: ignore[reportUnusedFunction]
        current = look_of(target.read_text(encoding="utf-8")) if target.is_file() else None
        return LabState(
            fights=[fight.name for fight in fights],
            look=current or Look(),
            replay=game.duels.replay,
            target=target.as_posix(),
        )

    @app.get("/api/replay")
    async def replay(  # pyright: ignore[reportUnusedFunction]
        fight: int, usual_rate: Literal["card", "lasting"], busy_below_ms: int, card_ms: int
    ) -> Replay:
        """The replay at normal speed: the page changes the speed itself, to slow everything
        down. So times that count for the viewer arrive multiplied by the speed."""
        if not 0 <= fight < len(fights):
            raise HTTPException(404)
        shown = fights[fight]
        settings = ReplaySettings(
            usual_rate=usual_rate,
            busy_below_ms=max(busy_below_ms, 0),
            card_ms=max(card_ms, 100),
            intro_ms=game.duels.replay.intro_ms,
            outro_ms=game.duels.replay.outro_ms,
            texts=game.duels.replay.texts,
        )
        data, duration_ms = replay_data(
            shown.result,
            shown.fighters,
            replay=settings,
            image_of=game.image_of,
            color_of=lambda card: game.rarities[card.rarity].color,
        )
        captions = [
            ShownCaption(
                at_ms=settings.intro_ms + round(1000 * caption.start),
                until_ms=settings.intro_ms + round(1000 * caption.until),
                text=caption.text,
            )
            for caption in shown.captions
        ]
        return Replay(data=data, duration_ms=duration_ms, captions=captions)

    @app.get("/api/template")
    async def template(look: Annotated[Look, Query()]) -> Template:  # pyright: ignore[reportUnusedFunction]
        return Template(text=template_of(look))

    @app.post("/api/open")
    async def open_template(body: Template) -> Look:  # pyright: ignore[reportUnusedFunction]
        """The look of an exported file."""
        look = look_of(body.text)
        if look is None:
            raise HTTPException(422, "The combat lab can't open this file: it didn't make it.")
        return look

    @app.put("/api/look")
    async def use(body: Look, replace: bool = False) -> Saved:  # pyright: ignore[reportUnusedFunction]
        """Use the look in the game: the overlay reads the file for the next duel."""
        if target.is_file() and not replace:
            existing = target.read_text(encoding="utf-8")
            if look_of(existing) is None:
                raise HTTPException(
                    409, f"{target.as_posix()} isn't from the combat lab. Replace it?"
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(template_of(body), encoding="utf-8", newline="\n")
        return Saved(path=target.as_posix())

    mount_kit(app)
    app.mount("/lab", StaticFiles(directory=PAGE), name="lab")
    return app
