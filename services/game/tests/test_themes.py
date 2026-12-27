"""Themes of the player page: the default, the seasons and the viewer's choice."""

from datetime import date
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import ValidationError

from tg_game.web import SessionStore, WebSettings, create_app
from tg_game.web.themes import SHARED_THEME, THEMES_DIR, Themes
from tg_runtime import CSRF_HEADER, ConfigStore
from tg_runtime.webserver import KIT_DIR

HEADERS = {CSRF_HEADER: "1"}
THEMES = {
    "plain": {"title": "Plain"},
    "night": {"title": "Night", "css": "night.css"},
    "mine": {"title": "Mine", "css": "mine.css"},
}
CONFIG = Path(__file__).parents[3] / "config"


def settings(**values: Any) -> WebSettings:
    return WebSettings.model_validate({"themes": THEMES, "assets_override_dir": None, **values})


def season(theme: str, first_day: str, last_day: str) -> dict[str, str]:
    return {"theme": theme, "first_day": first_day, "last_day": last_day}


async def client_for(tmp_path: Path, web: WebSettings, base: str = "http://localhost:8092"):
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    transport = httpx2.ASGITransport(app=create_app(web, sessions, None, []))
    async with httpx2.AsyncClient(transport=transport, base_url=base) as client:
        yield client
    await sessions.close()


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2026-11-30", "plain"),
        ("2026-12-01", "night"),
        ("2027-01-06", "night"),
        ("2027-01-07", "plain"),
        ("2027-07-01", "mine"),
        ("2027-07-02", "plain"),
    ],
)
def test_seasons_replace_the_default_also_across_new_year(day: str, expected: str):
    seasons = [season("night", "12-01", "01-06"), season("mine", "07-01", "07-01")]
    web = settings(theme="plain", seasons=seasons)
    assert Themes(web, today=lambda: date.fromisoformat(day)).default() == expected


def test_the_first_of_several_seasons_counts():
    seasons = [season("mine", "12-24", "12-26"), season("night", "12-01", "12-31")]
    themes = Themes(settings(seasons=seasons), today=lambda: date(2026, 12, 25))
    assert themes.default() == "mine"


@pytest.mark.parametrize(
    "wrong",
    [
        {"theme": "nope"},
        {"seasons": [season("nope", "12-01", "12-02")]},
        {"seasons": [season("night", "02-30", "03-01")]},
        {"seasons": [season("night", "1-1", "03-01")]},
    ],
)
def test_wrong_settings_are_refused(wrong: dict[str, Any]):
    with pytest.raises(ValidationError):
        settings(**wrong)


async def test_a_choice_wins_over_the_default_until_it_is_taken_back(tmp_path: Path):
    async for client in client_for(tmp_path, settings()):
        assert (await client.get("/theme.css")).text == SHARED_THEME

        chosen = await client.post("/api/theme", json={"theme": "night"}, headers=HEADERS)
        assert chosen.status_code == 204
        css = await client.get("/theme.css")
        assert "--tg-color-scheme: dark" in css.text
        assert css.headers["content-type"].startswith("text/css")
        assert css.headers["cache-control"] == "no-store"
        info = (await client.get("/api/theme")).json()
        assert info["chosen"] == "night"
        assert [t["title"] for t in info["themes"]] == ["Plain", "Night", "Mine"]

        await client.post("/api/theme", json={"theme": None}, headers=HEADERS)
        assert (await client.get("/theme.css")).text == SHARED_THEME
        assert (await client.get("/api/theme")).json()["chosen"] is None


async def test_unknown_themes_are_refused_and_removed_ones_forgotten(tmp_path: Path):
    web = settings(theme="night")
    async for client in client_for(tmp_path, web):
        unknown = await client.post("/api/theme", json={"theme": "../x"}, headers=HEADERS)
        assert unknown.status_code == 404
        client.cookies.set(web.theme_cookie, "removed")
        assert (await client.get("/api/theme")).json()["chosen"] is None
        assert "dark" in (await client.get("/theme.css")).text, "the default"


async def test_the_cookie_is_secure_on_the_internet(tmp_path: Path):
    web = settings(public_url="https://game.example.com")
    for base, secure in (("https://game.example.com", True), ("http://localhost:8092", False)):
        async for client in client_for(tmp_path, web, base):
            answer = await client.post("/api/theme", json={"theme": "night"}, headers=HEADERS)
            assert ("Secure" in answer.headers["set-cookie"]) is secure


def test_own_stylesheets_come_first_and_missing_ones_leave_the_standard_look(tmp_path: Path):
    web = settings(assets_override_dir=tmp_path)
    assert Themes(web).stylesheet("mine") == SHARED_THEME, "no such file"
    (tmp_path / "themes").mkdir()
    for name in ("mine", "night"):
        (tmp_path / "themes" / f"{name}.css").write_text(f"/* own {name} */", encoding="utf-8")
    assert "own mine" in Themes(web).stylesheet("mine")
    assert "own night" in Themes(web).stylesheet("night")


def variables(css: Path) -> set[str]:
    lines = css.read_text(encoding="utf-8").splitlines()
    return {line.split(":")[0].strip() for line in lines if line.strip().startswith("--")}


def test_shipped_themes_change_only_variables_that_exist():
    known = variables(KIT_DIR / "theme.css")
    for file in THEMES_DIR.glob("*.css"):
        assert variables(file) <= known, file.name


def test_the_shipped_configuration_names_shipped_stylesheets():
    web = ConfigStore(CONFIG).load("web", WebSettings)
    for theme in web.themes.values():
        assert theme.css is None or (THEMES_DIR / theme.css).is_file()


def test_the_shipped_default_theme_is_the_standard_look():
    web = ConfigStore(CONFIG).load("web", WebSettings)
    assert web.theme == "default"
    assert web.themes["default"].title == "Default"
    assert web.themes["default"].css is None
