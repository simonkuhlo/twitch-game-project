"""Which version of the game is running.

A release is a git tag ``vX.Y.Z`` that GitHub creates when a release is published (see
docs/dev/workflow.md#releases). The game runs from a clone, so the version is asked from git
instead of being written into a file that somebody has to update:

- ``0.5.0``             exactly the release
- ``0.5.0-3-gabc1234``  three commits after it, at commit ``abc1234``
- ``0.1.0-gabc1234``    no release tag in this clone: the package's version and the commit
- ``0.1.0``             no git or no clone (e.g. a downloaded zip): the package's version
"""

import re
import subprocess
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
"""The clone, when the package is installed from it (``uv sync`` links to the sources)."""

_RELEASE_TAG = re.compile(r"v(\d.*)")
_COMMIT_SUFFIX = re.compile(r"(-\d+)?-g[0-9a-f]+$")
_GIT_TIMEOUT = 5  # seconds


@cache
def tgame_version() -> str:
    """The version of the running code: read once, so a ``git pull`` while the game runs
    doesn't change it."""
    return read_version(PROJECT_ROOT)


def read_version(root: Path) -> str:
    """The version of the clone at ``root``, or the package's version if it isn't one."""
    described = _describe(root)
    if described is None:
        return _package_version()
    if release_tag := _RELEASE_TAG.fullmatch(described):
        return release_tag[1]
    return f"{_package_version()}-g{described}"


def release_of(version: str) -> str:
    """The release a version is based on: ``0.5.0-3-gabc1234`` → ``0.5.0``."""
    return _COMMIT_SUFFIX.sub("", version)


def _describe(root: Path) -> str | None:
    """``git describe``: the newest release tag plus the distance to it, or only the commit
    if there is no such tag. ``None`` if git can't tell."""
    # Checked here because git would also search the parent folders, and find another project.
    if not (root / ".git").exists():  # a folder, or a file in a worktree
        return None
    # --tags: GitHub creates lightweight tags. --match: not the housekeeping/* tags.
    # No --dirty: the settings page edits config/, so nearly every clone in use is modified.
    command = ["git", "describe", "--tags", "--match", "v[0-9]*", "--always"]
    try:
        result = subprocess.run(
            command, cwd=root, capture_output=True, text=True, timeout=_GIT_TIMEOUT, check=True
        )
    except OSError, subprocess.SubprocessError:  # git isn't installed, or refuses the folder
        return None
    return result.stdout.strip() or None


def _package_version() -> str:
    try:
        return version("tg-manager")
    except PackageNotFoundError:  # pragma: no cover - only when run from a plain checkout
        return "unknown"
