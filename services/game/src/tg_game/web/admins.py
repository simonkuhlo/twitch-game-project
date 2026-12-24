"""Who may use the admin area of the player page.

Admins are the broadcaster (the account the Twitch gateway signed in with, announced by
:class:`~tg_contracts.BroadcasterIdentified`) and the Twitch logins listed in
``config/web.toml`` as ``admins``. Dev logins (``dev_login``) are admins only when listed by
their id, ``dev-<name>``, so turning on dev logins can't hand out admin rights by name.
"""

from collections.abc import Iterable

from tg_contracts import Viewer

DEV_ID_PREFIX = "dev-"
"""Ids of viewers logged in with ``dev_login`` (and of the dev console's viewers)."""


def dev_names(admins: Iterable[str]) -> list[str]:
    """The names in ``admins`` that log in with a dev login."""
    return [name[len(DEV_ID_PREFIX) :] for name in admins if name.lower().startswith(DEV_ID_PREFIX)]


class AdminPolicy:
    def __init__(self, admins: Iterable[str], broadcaster: Viewer | None = None) -> None:
        self._admins = frozenset(name.lower() for name in admins)
        self.broadcaster = broadcaster
        """Always an admin; ``None`` until a gateway has told us."""

    def is_admin(self, viewer: Viewer) -> bool:
        if self.broadcaster is not None and viewer.id == self.broadcaster.id:
            return True
        name = viewer.id if viewer.id.startswith(DEV_ID_PREFIX) else viewer.login
        return name.lower() in self._admins
