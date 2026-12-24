"""``config/web.toml``: the player web page served by the game host."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from tg_runtime import is_wildcard


def _is_a_day(value: str) -> str:
    try:
        date.fromisoformat(f"2024-{value}")  # a leap year, so 02-29 is fine
    except ValueError:
        raise ValueError("must be a day of the year as MM-DD, e.g. 12-24") from None
    return value


Day = Annotated[str, Field(pattern=r"^\d\d-\d\d$"), AfterValidator(_is_a_day)]
"""A day of any year, ``MM-DD``."""


class ThemeSettings(BaseModel):
    """A look of the player page: ``[themes.<key>]``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    title: str = Field(min_length=1)
    """What viewers choose it by."""
    css: str | None = None
    """Its stylesheet: a file in ``themes`` in ``assets_override_dir``, or one the game ships
    (``night.css``, ``winter.css``). When not set: the standard look."""


class SeasonSettings(BaseModel):
    """Days of every year on which another theme is the default: ``[[seasons]]``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    theme: str
    """Key of the theme."""
    first_day: Day
    """``MM-DD``, by this computer's clock."""
    last_day: Day
    """``MM-DD``, included. Before ``first_day``: the season goes on into the next year."""

    def includes(self, day: date) -> bool:
        today = f"{day:%m-%d}"
        if self.first_day <= self.last_day:
            return self.first_day <= today <= self.last_day
        return today >= self.first_day or today <= self.last_day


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

    themes: dict[str, ThemeSettings] = Field(default_factory=dict[str, ThemeSettings])
    """The looks viewers can choose from, by key."""
    theme: str | None = None
    """Key of the theme viewers see who haven't chosen one. When not set: the standard look."""
    seasons: list[SeasonSettings] = Field(default_factory=list[SeasonSettings])
    """Days on which another theme takes the place of ``theme``. If several include today, the
    first one counts. A viewer's own choice stays."""

    @property
    def theme_cookie(self) -> str:
        return f"{self.cookie_prefix}_theme"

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

    @model_validator(mode="after")
    def _themes_exist(self) -> Self:
        used = [season.theme for season in self.seasons]
        if self.theme is not None:
            used.append(self.theme)
        for key in used:
            if key not in self.themes:
                known = ", ".join(self.themes) or "none"
                raise ValueError(f"there is no theme {key!r} in themes (there are: {known})")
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
