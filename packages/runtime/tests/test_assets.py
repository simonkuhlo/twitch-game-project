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


def test_folders_of_a_features_own_files_are_served_by_name(feature_assets: Path, tmp_path: Path):
    pictures = tmp_path / "data" / "demo" / "pictures"
    pictures.mkdir(parents=True)
    (pictures / "a.png").write_text("mine", encoding="utf-8")
    (pictures.parent / "private.txt").write_text("private", encoding="utf-8")
    override = tmp_path / "assets"
    resolver = AssetResolver({"demo": feature_assets}, override, {"demo": {"pictures": pictures}})

    assert resolver.resolve("demo", "pictures/a.png") == pictures.resolve() / "a.png"
    for refused in ("pictures/../private.txt", "private.txt", "pictures", "pictures/"):
        assert resolver.resolve("demo", refused) is None
    assert resolver.resolve("other", "pictures/a.png") is None

    (override / "demo" / "pictures").mkdir(parents=True)
    (override / "demo" / "pictures" / "a.png").write_text("custom", encoding="utf-8")
    found = resolver.resolve("demo", "pictures/a.png")
    assert found is not None
    assert found.read_text(encoding="utf-8") == "custom"


@pytest.mark.parametrize("name", ["evil.js", "evil.JS", "evil.mjs"])
def test_scripts_come_from_the_feature_or_an_override_never_from_served_folders(
    feature_assets: Path, tmp_path: Path, name: str
):
    folder, override = tmp_path / "pictures", tmp_path / "assets"
    folder.mkdir()
    (folder / name).write_text("theirs", encoding="utf-8")
    resolver = AssetResolver({"demo": feature_assets}, override, {"demo": {"pictures": folder}})
    assert resolver.resolve("demo", f"pictures/{name}") is None

    (override / "demo" / "pictures").mkdir(parents=True)
    (override / "demo" / "pictures" / name).write_text("mine", encoding="utf-8")
    found = resolver.resolve("demo", f"pictures/{name}")
    assert found is not None
    assert found.read_text(encoding="utf-8") == "mine"
