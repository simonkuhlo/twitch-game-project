"""The admin area's player list: the players of every feature, merged, ranked and sorted."""

import asyncio
from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from tg_contracts import Viewer
from tg_runtime import AdminContribution, PlayerRow


class PlayerColumn(BaseModel):
    key: str
    """``<feature>/<column>``: the key in :attr:`PlayerListEntry.values` and for sorting."""
    title: str


class PlayerListEntry(Viewer):
    values: dict[str, str | int | float]


class PlayerList(BaseModel):
    columns: list[PlayerColumn]
    players: list[PlayerListEntry]
    total: int
    """How many players match, shown or not."""


def player_columns(contributions: Sequence[AdminContribution]) -> list[PlayerColumn]:
    return [
        PlayerColumn(key=f"{c.feature}/{key}", title=title)
        for c in contributions
        for key, title in c.columns.items()
    ]


async def find_players(
    contributions: Sequence[AdminContribution], query: str
) -> list[PlayerListEntry]:
    """Asks every feature at the same time."""
    finders = [(c.feature, c.find_players) for c in contributions if c.find_players]
    found = await asyncio.gather(*(find(query) for _, find in finders))
    return merge_players({feature: rows for (feature, _), rows in zip(finders, found, strict=True)})


def merge_players(found: Mapping[str, Sequence[PlayerRow]]) -> list[PlayerListEntry]:
    """One entry per player with the values of every feature. ``found``: feature → its rows. If
    they disagree about a name, the first feature wins."""
    merged: dict[str, PlayerListEntry] = {}
    for feature, rows in found.items():
        for row in rows:
            entry = merged.setdefault(
                row.player.id, PlayerListEntry(**row.player.model_dump(), values={})
            )
            entry.values.update({f"{feature}/{key}": value for key, value in row.values.items()})
    return list(merged.values())


def rank_players(players: Sequence[PlayerListEntry], query: str) -> list[PlayerListEntry]:
    """Exact login matches first, then logins starting with ``query``, then the rest, each by
    display name."""
    q = query.lower()

    def rank(player: PlayerListEntry) -> tuple[int, str]:
        login = player.login.lower()
        closeness = 0 if login == q else 1 if login.startswith(q) else 2
        return closeness, player.display_name.lower()

    return sorted(players, key=rank)


def sort_players(
    players: Sequence[PlayerListEntry], key: str, *, descending: bool
) -> list[PlayerListEntry]:
    """By ``name``, ``login`` or a column. Equal ones keep their order; players without a value
    in the column come last either way."""

    def value(player: PlayerListEntry) -> str | int | float | None:
        if key == "name":
            return player.display_name
        return player.login if key == "login" else player.values.get(key)

    def rank(player: PlayerListEntry) -> tuple[bool, str | int | float]:
        found = value(player)
        # Numbers and texts can't be compared; a column should have only one of them.
        return (True, found.lower()) if isinstance(found, str) else (False, found or 0)

    known = [player for player in players if value(player) is not None]
    unknown = [player for player in players if value(player) is None]
    return [*sorted(known, key=rank, reverse=descending), *unknown]
