"""What features contribute to the player web page, and how their routes learn who is asking.

A feature calls ``ctx.web(...)`` in ``setup`` to contribute

- an API router (FastAPI ``APIRouter``), served under ``/f/<feature>/api/``, and/or
- a folder of static pages (HTML, JS, CSS, images), served under ``/f/<feature>/``,
  with the feature's assets (the same files the overlay uses) under ``/f/<feature>/assets/``.

The web server that serves them (the game host's, see ``tg_game.web``) logs viewers in and
puts the logged-in :class:`~tg_contracts.Viewer` on each request. Routes get it with the
:data:`CurrentViewer` dependency::

    router = APIRouter()

    @router.get("/me")
    async def me(viewer: CurrentViewer) -> dict[str, str]:
        return {"name": viewer.display_name}

A request without a login gets ``401`` before the route runs.

Features can also contribute to the page's **admin area** with ``ctx.admin(...)`` (see
:class:`AdminContribution`): an admin router, served under ``/f/<feature>/api/admin/`` and
reachable by admins only (the server checks this for every route, so feature code can't
forget it), tabs shown for each player, a way to find players together with columns for the
player list, and pages that aren't about one player: pages of their own in the menu (e.g. the
catalog editor) and tools (e.g. balancing).
Admin routes may still take :data:`CurrentAdmin` to know who made the change. That is an
:class:`Admin`, not a ``Viewer``: the streamer can use the admin area without a login, and must
never be taken for a player.

``ctx.guided_setup(...)`` adds a page that leads the streamer through setting the feature up
(see :class:`SetupContribution`).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from tg_contracts import Viewer


@dataclass(frozen=True)
class WebContribution:
    """One feature's part of the player web page."""

    feature: str
    """The feature key; its routes and pages live under ``/f/<feature>/``."""
    title: str
    """Shown in the page's navigation, e.g. "Trading card game"."""
    router: APIRouter | None = None
    """Served under ``/f/<feature>/api/``."""
    pages_dir: Path | None = None
    """Served under ``/f/<feature>/``; its ``index.html`` is the feature's page."""
    assets_dir: Path | None = None
    """The feature's assets, served under ``/f/<feature>/assets/`` (with ``pages_dir``)."""
    served_folders: Mapping[str, Path] = field(default_factory=dict[str, Path])
    """Folders of the feature's own files served with the assets, by name."""


@dataclass(frozen=True)
class PlayerRow:
    """What a feature tells the admin area's player list about one player."""

    player: Viewer
    values: Mapping[str, str | int | float] = field(default_factory=dict[str, str | int | float])
    """Column key (see :attr:`AdminContribution.columns`) → value. Use one type per column, so
    that sorting makes sense; a missing value is shown empty and sorted last."""


type PlayerFinder = Callable[[str], Awaitable[Sequence[PlayerRow]]]
"""``find(query)``: every player whose login or display name contains ``query`` (any case), in
any order; all players for an empty query. All of them, because the list is sorted across
features before it is cut into pages."""


@dataclass(frozen=True)
class AdminModule:
    """An ES module a feature adds to the admin area: a player's tab, a page or a tool."""

    key: str
    """Unique among the feature's tabs, and among its pages and tools; part of the address:
    ``/admin/players/<id>/<feature>/<key>`` or ``/admin/f/<feature>/<key>``."""
    title: str
    module: str
    """URL of the module. A tab exports ``PlayerTab({ player, base })`` (``player`` is a
    :class:`Viewer` as JSON), a page or tool ``AdminPage({ base })``, both Preact components.
    ``base`` is the address they are shown at."""


@dataclass(frozen=True)
class AdminContribution:
    """One feature's part of the admin area (see the module docs)."""

    feature: str
    title: str
    """Names the feature where several features' tabs or columns meet, e.g. "Cards"."""
    router: APIRouter | None = None
    """Served under ``/f/<feature>/api/admin/``, to admins only."""
    tabs: tuple[AdminModule, ...] = ()
    """What the page of one player shows: this feature's data of them, by topic."""
    find_players: PlayerFinder | None = None
    """How the player list finds this feature's players."""
    columns: Mapping[str, str] = field(default_factory=dict[str, str])
    """Column key → title: what ``find_players`` adds to the player list."""
    pages: tuple[AdminModule, ...] = ()
    """Pages with an entry of their own in the menu."""
    tools: tuple[AdminModule, ...] = ()
    """Pages listed under *Tools* in the menu."""


@dataclass
class SetupContribution:
    """One feature's guided setup: a page of the admin area at ``/admin/setup/<feature>``."""

    feature: str
    title: str
    """As shown, with :data:`SETUP_TITLE_PREFIX`, e.g. "Setup: Trading card game"."""
    module: str
    """URL of an ES module that exports ``SetupPage({ base })``, a Preact component."""
    ready: bool
    """Whether the feature can be used. Changes with ``ctx.report_setup``."""

    @property
    def page(self) -> str:
        return f"{SETUP_PAGES}{self.feature}"


SETUP_PAGES = "/admin/setup/"

SETUP_TITLE_PREFIX = "Setup: "
"""In front of the name of every feature's setup, so they are all named alike."""


@dataclass(frozen=True)
class Admin:
    """Who uses the admin area."""

    login: str
    """For the log: the viewer's login, or :data:`OPERATOR`."""
    viewer: Viewer | None = None
    """``None``: the streamer, who came from the manager on this computer without a login."""


OPERATOR = "(this computer)"
"""``Admin.login`` of the streamer without a login. No Twitch login can look like this."""


def viewer_of(request: Request) -> Viewer | None:
    """The viewer the web server logged in for this request, ``None`` if nobody is."""
    viewer: object = getattr(request.state, "viewer", None)
    return viewer if isinstance(viewer, Viewer) else None


def require_viewer(request: Request) -> Viewer:
    """FastAPI dependency: the logged-in viewer, or ``401``."""
    viewer = viewer_of(request)
    if viewer is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    return viewer


# A plain alias, not a ``type`` statement: FastAPI must see the Annotated form directly.
CurrentViewer = Annotated[Viewer, Depends(require_viewer)]
"""Route parameter type for the logged-in viewer: ``async def route(viewer: CurrentViewer)``."""


def is_admin(request: Request) -> bool:
    """Whether the web server lets this request use the admin area."""
    return isinstance(getattr(request.state, "admin", None), Admin)


def require_admin(request: Request) -> Admin:
    """FastAPI dependency: the admin; ``401`` without a login, ``403`` if no admin."""
    admin: object = getattr(request.state, "admin", None)
    if isinstance(admin, Admin):
        return admin
    require_viewer(request)
    raise HTTPException(status_code=403, detail="Admins only")


CurrentAdmin = Annotated[Admin, Depends(require_admin)]
"""Route parameter type for who uses the admin area: ``async def route(admin: CurrentAdmin)``."""
