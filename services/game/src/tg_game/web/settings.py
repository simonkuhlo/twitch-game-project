"""``config/web.toml``: the player web page served by the game host."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WebSettings(BaseModel):
    """``config/web.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    enabled: bool = True
    """Serve the player page, where viewers log in and manage what features offer them."""
    host: str = "127.0.0.1"
    """Address to listen on. ``127.0.0.1``: this computer only. ``0.0.0.0``: also other
    devices in your network (LAN); the page is plain HTTP, so only do this at home."""
    port: int = Field(default=8092, ge=0, le=65535)
    login: Literal["device_code", "redirect"] = "device_code"
    """How viewers log in with Twitch. ``device_code``: the page shows a code the viewer
    confirms on twitch.tv/activate; works from any address. ``redirect``: a classic "Log in
    with Twitch" redirect; Twitch only allows it back to ``localhost`` (or HTTPS), so it
    works on this computer only. Both need ``client_id`` in ``config/twitch.toml``."""
    redirect_url: str = "http://localhost:8092/login/callback"
    """For ``login = "redirect"``: where Twitch sends the viewer back. Must be registered as an
    OAuth Redirect URL of your Twitch application, character for character."""
    dev_login: bool = False
    """Offer a login without Twitch (type any name), for testing. Its viewers have the id
    ``dev-<name>``, like the dev console's. Never enable it when others can reach the page."""
    session_days: int = Field(default=30, ge=1)
    """How long a login lasts."""
    assets_override_dir: Path | None = Path("assets")
    """Files here replace a feature's own assets with the same path, e.g.
    ``assets/cards/images/weapon.svg`` replaces the cards feature's default weapon image.
    The same override folder is used by the overlay."""
    admins: list[str] = Field(default_factory=list)
    """Twitch logins (any case) who may use the admin area, besides the broadcaster, who
    always may. Dev logins count only when listed as ``dev-<name>``. A login that is renamed
    on Twitch loses access until it is updated here."""
