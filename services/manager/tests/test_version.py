"""The version comes from the release tags of the clone."""

import subprocess
from importlib.metadata import version
from pathlib import Path

import pytest

from tg_manager.version import read_version, release_of

PACKAGE = version("tg-manager")


def git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    config = [*identity, "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
    result = subprocess.run(
        ["git", *config, *args], cwd=root, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def commit(root: Path) -> str:
    git(root, "commit", "--allow-empty", "-m", "work")
    return git(root, "rev-parse", "--short", "HEAD")


@pytest.fixture(autouse=True)
def patient(monkeypatch: pytest.MonkeyPatch) -> None:
    """The game doesn't wait long for git, but on a busy computer it can take a while to start."""
    monkeypatch.setattr("tg_manager.version._GIT_TIMEOUT", 120)


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    git(tmp_path, "init")
    commit(tmp_path)
    return tmp_path


def test_a_release(clone: Path):
    git(clone, "tag", "v0.5.0")
    assert read_version(clone) == "0.5.0"


def test_commits_after_a_release(clone: Path):
    git(clone, "tag", "v0.5.0")
    commit(clone)
    head = commit(clone)
    assert read_version(clone) == f"0.5.0-2-g{head}"


def test_other_tags_are_not_releases(clone: Path):
    git(clone, "tag", "housekeeping/2026-12-23")
    git(clone, "tag", "vampire")
    head = git(clone, "rev-parse", "--short", "HEAD")
    assert read_version(clone) == f"{PACKAGE}-g{head}"


def test_without_a_clone_it_is_the_package_version(clone: Path):
    git(clone, "tag", "v0.5.0")
    inside = clone / "somewhere"  # git alone would find the clone around it
    inside.mkdir()
    assert read_version(inside) == PACKAGE


def test_without_git_it_is_the_package_version(clone: Path, monkeypatch: pytest.MonkeyPatch):
    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("git")

    git(clone, "tag", "v0.5.0")
    monkeypatch.setattr(subprocess, "run", missing)
    assert read_version(clone) == PACKAGE


@pytest.mark.parametrize(
    ("full", "release"),
    [
        ("0.5.0", "0.5.0"),
        ("0.5.0-3-gabc1234", "0.5.0"),
        ("0.1.0-gabc1234", "0.1.0"),
        ("1.0.0-rc.1", "1.0.0-rc.1"),
        ("unknown", "unknown"),
    ],
)
def test_release_of(full: str, release: str):
    assert release_of(full) == release
