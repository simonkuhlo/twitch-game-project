"""``config/web.toml``: the player web page served by the game host."""

from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from tg_runtime import is_wildcard


class WebSettings(BaseModel):
    """``config/web.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    enabled: bool = True
    """Serve the player page, where viewers log in and manage what features offer them."""
    host: str = "127.0.0.1"
    """Address to listen on. ``127.0.0.1``: this computer only. ``0.0.0.0``: also other
    devices in your network (LAN); the page is plain HTTP, so only do this at home."""
    port: int = Field(default=8092, ge=0, le=65535)
    public_url: str | None = None
    """The address viewers open the page at, e.g. ``https://game.example.com`` (a tunnel) or
    ``http://192.168.1.5:8092`` (your network): links in chat start with it. When not set,
    they are built from ``host`` and ``port``, with ``localhost`` for ``127.0.0.1`` and
    ``0.0.0.0``, which only works on this computer. The page answers to this name, but it
    doesn't open the page to anyone: ``host`` or a tunnel does. Empty text: not set."""
    login: Literal["device_code", "redirect"] = "device_code"
    """How viewers log in with Twitch. ``device_code``: the page shows a code the viewer
    confirms on twitch.tv/activate; works from any address. ``redirect``: one click on "Log in
    with Twitch"; works at an HTTPS ``public_url`` and on ``localhost``, whose
    ``/login/callback`` addresses must be registered in your Twitch application. Both need
    ``client_id`` in ``config/twitch.toml``."""
    dev_login: bool = False
    """Offer a login without Twitch (type any name), for testing. Its viewers have the id
    ``dev-<name>``, like the dev console's. Refused together with an HTTPS ``public_url``."""
    cookie_prefix: str = Field(default="tgame", pattern=r"^[A-Za-z0-9_]+$")
    """Start of the login cookies' names. Browsers share cookies between all ports of a computer,
    so two games on one computer need different ones, or logging in to one logs out of the
    other. Changing it logs everyone out."""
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
    admin_from_internet: bool = False
    """Offer the admin area at an HTTPS ``public_url`` too. When off, admins use it on this
    computer or in your network only."""
    operator_link_seconds: int = Field(default=60, ge=5, le=3600)
    """How long a link to the admin area works that you open in the manager. It works once."""
    operator_hours: int = Field(default=12, ge=1)
    """How long such a link keeps you signed in to the admin area on this computer."""

    @property
    def session_cookie(self) -> str:
        return f"{self.cookie_prefix}_session"

    @property
    def operator_cookie(self) -> str:
        return f"{self.cookie_prefix}_operator"

    @property
    def login_cookie(self) -> str:
        """The redirect login under way: ``<state>.<PKCE verifier>.<page to return to>``."""
        return f"{self.cookie_prefix}_login"

    @property
    def internet_host(self) -> str | None:
        """Host (with port, if any) of an HTTPS ``public_url``: the page is on the internet."""
        parts = urlsplit(self.public_url or "")
        return parts.netloc.lower() if parts.scheme == "https" else None

    @property
    def public_name(self) -> str | None:
        """Host name of ``public_url``, without the port."""
        return urlsplit(self.public_url or "").hostname

    @model_validator(mode="after")
    def _no_dev_login_on_the_internet(self) -> Self:
        if self.dev_login and self.internet_host is not None:
            raise ValueError(
                "dev_login lets anyone log in as anyone: turn it off, or remove the https "
                "public_url while testing"
            )
        return self

    @field_validator("public_url")
    @classmethod
    def _is_a_base_url(cls, value: str | None) -> str | None:
        if not value:  # an environment variable can only say "none" with an empty text
            return None
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("must be a full address like http://192.168.1.5:8092")
        if is_wildcard(parts.hostname):
            raise ValueError(f"no browser can open {parts.hostname}; use this computer's address")
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            raise ValueError("must end after the host and port, without a path")
        return value.rstrip("/")
