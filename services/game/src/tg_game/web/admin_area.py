"""The admin area's API. Every route checks the viewer against
:class:`~tg_game.web.admins.AdminPolicy` on every request.

- ``/api/admin/menu``              the features' admin pages, tools, tabs and setups
- ``POST /api/admin/restart``      restart the whole system to apply saved changes
- ``/api/admin/players?q=&sort=``  players of every feature with their columns
- ``/api/admin/players/{id}``      one player
- ``/f/<feature>/api/admin/*``     the feature's admin router (``ctx.admin(router=...)``)
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from tg_contracts import Viewer
from tg_game.web.players import (
    PlayerList,
    find_players,
    player_columns,
    rank_players,
    sort_players,
)
from tg_runtime import (
    AdminContribution,
    AdminModule,
    CurrentAdmin,
    SetupContribution,
    require_admin,
)

logger = logging.getLogger(__name__)

type OnRestart = Callable[[str], Awaitable[None]]
"""Called with the login of the admin who wants to restart the system."""


class AdminEntry(BaseModel):
    """One :class:`~tg_runtime.AdminModule`, as the admin page needs it."""

    feature: str
    feature_title: str
    key: str
    title: str
    module: str


class AdminMenu(BaseModel):
    pages: list[AdminEntry]
    tools: list[AdminEntry]
    tabs: list[AdminEntry]
    """Shown for each player."""
    setups: list[SetupEntry]


class SetupEntry(BaseModel):
    """One feature's guided setup, at ``/admin/setup/<feature>``."""

    feature: str
    title: str
    module: str
    ready: bool


def admin_router(
    contributions: Sequence[AdminContribution],
    setups: Sequence[SetupContribution],
    on_restart: OnRestart | None,
) -> APIRouter:
    router = APIRouter()
    _add_menu_route(router, contributions, setups)
    _add_restart_route(router, on_restart)
    _add_player_routes(router, contributions)
    for contribution in contributions:
        if contribution.router is not None:
            router.include_router(
                contribution.router,
                prefix=f"/f/{contribution.feature}/api/admin",
                dependencies=[Depends(require_admin)],
            )
    return router


def _add_menu_route(
    router: APIRouter,
    contributions: Sequence[AdminContribution],
    setups: Sequence[SetupContribution],
) -> None:
    def entries(pick: Callable[[AdminContribution], Sequence[AdminModule]]) -> list[AdminEntry]:
        return [
            AdminEntry(
                feature=c.feature, feature_title=c.title, key=m.key, title=m.title, module=m.module
            )
            for c in contributions
            for m in pick(c)
        ]

    pages = entries(lambda c: c.pages)
    tools = entries(lambda c: c.tools)
    tabs = entries(lambda c: c.tabs)

    @router.get("/api/admin/menu")
    async def admin_menu(_: CurrentAdmin) -> AdminMenu:  # pyright: ignore[reportUnusedFunction]
        return AdminMenu(
            pages=pages,
            tools=tools,
            tabs=tabs,
            setups=[
                SetupEntry(feature=s.feature, title=s.title, module=s.module, ready=s.ready)
                for s in setups  # built anew, because `ready` changes
            ],
        )


def _add_restart_route(router: APIRouter, on_restart: OnRestart | None) -> None:
    @router.post("/api/admin/restart", status_code=202)
    async def restart(admin: CurrentAdmin) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        """Answers before the restart; the page then waits for another run (``/api/reach``)."""
        if on_restart is None:
            raise HTTPException(503, "The system can't be restarted from here.")
        logger.info("Admin %s restarts the system", admin.login)
        await on_restart(admin.login)
        return {"ok": True}


def _add_player_routes(router: APIRouter, contributions: Sequence[AdminContribution]) -> None:
    columns = player_columns(contributions)
    sort_keys = {"name", "login", *(column.key for column in columns)}

    @router.get("/api/admin/players")
    async def list_players(  # pyright: ignore[reportUnusedFunction]
        _: CurrentAdmin,
        q: Annotated[str, Query(max_length=50)] = "",
        sort: Annotated[str, Query(max_length=100)] = "",
        limit: Annotated[int, Query(ge=1, le=1000)] = 50,
    ) -> PlayerList:
        """``sort``: ``name``, ``login`` or a column's key, with a leading ``-`` for descending
        order. Without it, the best matches come first."""
        key = sort.removeprefix("-")
        if key and key not in sort_keys:
            raise HTTPException(422, f"Can't sort by {key!r}.")
        query = q.strip()
        found = rank_players(await find_players(contributions, query), query)
        if key:
            found = sort_players(found, key, descending=sort.startswith("-"))
        return PlayerList(columns=columns, players=found[:limit], total=len(found))

    @router.get("/api/admin/players/{player_id}")
    async def one_player(player_id: str, _: CurrentAdmin) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        for player in await find_players(contributions, ""):
            if player.id == player_id:
                return Viewer(id=player.id, login=player.login, display_name=player.display_name)
        raise HTTPException(404, "No feature knows this player.")
