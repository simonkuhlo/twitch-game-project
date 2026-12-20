from pathlib import Path

import pytest

from tg_runtime import AssetResolver


@pytest.fixture
def feature_assets(tmp_path: Path) -> Path:
    assets = tmp_path / "feature" / "assets"
    (assets / "cues").mkdir(parents=True)
    (assets / "cues" / "hello.html").write_text("packaged", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    return assets


def test_override_dir_wins_over_feature_assets(feature_assets: Path, tmp_path: Path):
    override = tmp_path / "assets"
    (override / "demo" / "cues").mkdir(parents=True)
    (override / "demo" / "cues" / "hello.html").write_text("custom", encoding="utf-8")

    resolved = AssetResolver({"demo": feature_assets}, override).resolve("demo", "cues/hello.html")

    assert resolved is not None
    assert resolved.read_text(encoding="utf-8") == "custom"


def test_falls_back_to_feature_assets(feature_assets: Path, tmp_path: Path):
    resolver = AssetResolver({"demo": feature_assets}, tmp_path / "empty")

    assert (
        resolver.resolve("demo", "cues/hello.html") == feature_assets.resolve() / "cues/hello.html"
    )


@pytest.mark.parametrize("path", ["../../secret.txt", "missing.png"])
def test_rejects_traversal_and_missing_files(feature_assets: Path, path: str):
    assert AssetResolver({"demo": feature_assets}, None).resolve("demo", path) is None


def test_override_cannot_escape_its_feature_folder(feature_assets: Path, tmp_path: Path):
    override = tmp_path / "assets"
    (override / "other").mkdir(parents=True)
    (override / "other" / "x.svg").write_text("other feature", encoding="utf-8")

    resolver = AssetResolver({"demo": feature_assets}, override)

    assert resolver.resolve("demo", "../other/x.svg") is None


def test_unknown_feature_resolves_to_none(feature_assets: Path, tmp_path: Path):
    override = tmp_path / "assets"
    (override / "other").mkdir(parents=True)
    (override / "other" / "x.svg").write_text("override only", encoding="utf-8")

    resolver = AssetResolver({"demo": feature_assets}, override)

    assert resolver.resolve("other", "x.svg") is None, "only installed features are served"
