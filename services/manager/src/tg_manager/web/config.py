"""The settings editor's API: ``/api/config`` and ``/api/config/{section}``."""

import logging

from fastapi import APIRouter

from tg_manager.api import (
    FieldError,
    OverrideInfo,
    SaveRequest,
    SaveResult,
    SectionDetails,
    SectionSummary,
)
from tg_manager.config_editor import (
    ConfigPath,
    ConfigSection,
    SaveRejectedError,
    SectionView,
    StaleVersionError,
)
from tg_manager.manager import Manager
from tg_manager.web.errors import ApiProblem

logger = logging.getLogger(__name__)


def config_router(manager: Manager) -> APIRouter:
    router = APIRouter(prefix="/api/config")

    def section_of(key: str) -> ConfigSection:
        try:
            return manager.sections[key]
        except KeyError:
            raise ApiProblem(404, f"No config section {key!r}") from None

    @router.get("")
    async def sections() -> list[SectionSummary]:  # pyright: ignore[reportUnusedFunction]
        return [
            SectionSummary(key=s.key, title=s.title, applies=s.applies)
            for s in manager.sections.values()
        ]

    @router.get("/{key:path}")
    async def read_section(key: str) -> SectionDetails:  # pyright: ignore[reportUnusedFunction]
        return SectionDetails.model_validate(_details(manager.editor.view(section_of(key))))

    @router.put("/{key:path}", responses={409: {}, 422: {}})
    async def save_section(key: str, request: SaveRequest) -> SaveResult:  # pyright: ignore[reportUnusedFunction]
        section = section_of(key)
        try:
            changed = manager.editor.save(
                section, request.value, version=request.version, check=manager.check_config
            )
        except StaleVersionError as error:
            raise ApiProblem(409, f"{error}. Reload the section.") from None
        except SaveRejectedError as error:
            errors = [FieldError(path=list(path), message=text) for path, text in error.errors]
            raise ApiProblem(422, str(error), errors) from None
        if changed:
            logger.info("Saved %s: %s", key, ", ".join(_dotted(p) for p in changed))
            manager.config_saved()
        details = _details(manager.editor.view(section))
        return SaveResult.model_validate({**details, "changed": [list(p) for p in changed]})

    return router


def _details(view: SectionView) -> dict[str, object]:
    """The fields of :class:`SectionDetails` (and of :class:`SaveResult`, which adds one)."""
    return {
        "key": view.section.key,
        "title": view.section.title,
        "applies": view.section.applies,
        "file": view.file.as_posix(),
        "schema": view.section.model.model_json_schema(),
        "value": view.value,
        "error": view.error,
        "overrides": [OverrideInfo(path=list(o.path), source=o.source) for o in view.overrides],
        "secrets": [list(path) for path in view.secrets],
        "version": view.version,
    }


def _dotted(path: ConfigPath) -> str:
    return ".".join(str(part) for part in path)
