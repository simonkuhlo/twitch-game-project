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
forget it), a panel shown for each player the admin looks up, a way to find players, and
tool pages that aren't about one player (e.g. balancing, editing the catalog).
Admin routes may still take :data:`CurrentAdmin` to know who made the change.
"""

from collections.abc import Awaitable, Callable, Mapping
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
    """Shown in the page's navigation, e.g. "Your cards"."""
    router: APIRouter | None = None
    """Served under ``/f/<feature>/api/``."""
    pages_dir: Path | None = None
    """Served under ``/f/<feature>/``; its ``index.html`` is the feature's page."""
    assets_dir: Path | None = None
    """The feature's assets, served under ``/f/<feature>/assets/`` (with ``pages_dir``)."""
    served_folders: Mapping[str, Path] = field(default_factory=dict[str, Path])
    """Folders of the feature's own files served with the assets, by name."""


type PlayerFinder = Callable[[str, int], Awaitable[list[Viewer]]]
"""``find(query, limit)``: up to ``limit`` players whose login or display name contains
``query`` (any case), best matches first. An empty query lists players without filtering."""


@dataclass(frozen=True)
class AdminTool:
    """A page of the admin area that isn't about one player."""

    key: str
    """Unique within the feature; the admin page links to it as ``?tool=<feature>/<key>``."""
    title: str
    module: str
    """URL of an ES module exporting ``AdminPage()``, a Preact component."""


@dataclass(frozen=True)
class AdminContribution:
    """One feature's part of the admin area (see the module docs)."""

    feature: str
    title: str
    """Heading of the feature's panel on a player, e.g. "Cards"."""
    router: APIRouter | None = None
    """Served under ``/f/<feature>/api/admin/``, to admins only."""
    panel: str | None = None
    """URL of an ES module exporting ``PlayerPanel({ player })``, a Preact component that shows
    and edits this feature's data of one player (``player`` is a :class:`Viewer` as JSON)."""
    find_players: PlayerFinder | None = None
    """How the admin search finds this feature's players."""
    tools: tuple[AdminTool, ...] = ()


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
    """Whether the web server judged the logged-in viewer an admin."""
    return viewer_of(request) is not None and getattr(request.state, "admin", False) is True


def require_admin(request: Request) -> Viewer:
    """FastAPI dependency: the logged-in admin; ``401`` without a login, ``403`` if no admin."""
    viewer = require_viewer(request)
    if not is_admin(request):
        raise HTTPException(status_code=403, detail="Admins only")
    return viewer


CurrentAdmin = Annotated[Viewer, Depends(require_admin)]
"""Route parameter type for the logged-in admin: ``async def route(admin: CurrentAdmin)``."""
