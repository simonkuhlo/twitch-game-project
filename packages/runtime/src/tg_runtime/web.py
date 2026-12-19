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
"""

from dataclasses import dataclass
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
