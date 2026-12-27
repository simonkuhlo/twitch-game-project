"""The themes of the player page: stylesheets that change the shared ``--tg-*`` variables.

- ``/theme.css``        the look for this browser: the shared theme, then the stylesheet of the
                        viewer's theme, else of today's default. Every page loads it through
                        ``player.css``, so it is right before anything is drawn
- ``GET /api/theme``    the themes to choose from, and the viewer's choice
- ``POST /api/theme``   choose one, or none to follow the default

The choice is a cookie: it needs no login, and nothing is stored about a player.
"""

import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from tg_game.web.settings import WebSettings
from tg_runtime import NO_STORE, AssetResolver

logger = logging.getLogger(__name__)

THEMES_DIR = Path(__file__).parent / "themes"
OVERRIDE_FOLDER = "themes"
"""Folder in ``assets_override_dir`` with the streamer's own stylesheets."""
SHARED_THEME = '@import url("/static/common/theme.css");\n'  # look-ok: the kit's own
COOKIE_SECONDS = 365 * 86400


class ThemeLink(BaseModel):
    key: str
    title: str


class ThemeInfo(BaseModel):
    themes: list[ThemeLink]
    chosen: str | None
    """The viewer's choice; ``None`` follows the default."""


class ThemeChoice(BaseModel):
    theme: str | None


class Themes:
    """Which theme a request gets, and its stylesheet."""

    def __init__(self, settings: WebSettings, today: Callable[[], date] = date.today) -> None:
        self._settings = settings
        self._today = today
        self._files = AssetResolver({OVERRIDE_FOLDER: THEMES_DIR}, settings.assets_override_dir)

    def default(self) -> str | None:
        """Today's theme for viewers who chose none: the first season it falls in, else
        ``theme``."""
        day = self._today()
        for season in self._settings.seasons:
            if season.includes(day):
                return season.theme
        return self._settings.theme

    def chosen(self, request: Request) -> str | None:
        """The viewer's theme, unless the streamer has removed it since."""
        key = request.cookies.get(self._settings.theme_cookie)
        return key if key in self._settings.themes else None

    def stylesheet(self, key: str | None) -> str:
        theme = self._settings.themes.get(key) if key is not None else None
        if theme is None or theme.css is None:
            return SHARED_THEME
        file = self._files.resolve(OVERRIDE_FOLDER, theme.css)
        if file is None:
            logger.warning("Stylesheet %s of the theme %r not found", theme.css, key)
            return SHARED_THEME
        return SHARED_THEME + file.read_text(encoding="utf-8")


def theme_router(
    settings: WebSettings, themes: Themes, at_public_address: Callable[[Request], bool]
) -> APIRouter:
    router = APIRouter()

    @router.get("/theme.css", include_in_schema=False)  # look-ok: the address to swap it at
    def stylesheet(request: Request) -> Response:  # pyright: ignore[reportUnusedFunction]
        css = themes.stylesheet(themes.chosen(request) or themes.default())
        return Response(css, media_type="text/css", headers=NO_STORE)

    @router.get("/api/theme")
    async def info(request: Request) -> ThemeInfo:  # pyright: ignore[reportUnusedFunction]
        links = [ThemeLink(key=key, title=theme.title) for key, theme in settings.themes.items()]
        return ThemeInfo(themes=links, chosen=themes.chosen(request))

    @router.post("/api/theme", status_code=204)
    async def choose(choice: ThemeChoice, request: Request, response: Response) -> None:  # pyright: ignore[reportUnusedFunction]
        if choice.theme is None:
            response.delete_cookie(settings.theme_cookie)
            return
        if choice.theme not in settings.themes:
            raise HTTPException(status_code=404, detail="There is no such theme.")
        response.set_cookie(
            settings.theme_cookie,
            choice.theme,
            max_age=COOKIE_SECONDS,
            httponly=True,
            samesite="strict",
            secure=at_public_address(request),
        )

    return router
