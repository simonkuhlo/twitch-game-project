"""The settings editor's API: ``/api/config`` and ``/api/config/{section}``, plus export and
import (``/api/config/export``, ``/api/config/import`` for all sections,
``/api/config/{section}/export|import`` for one)."""

import asyncio
import logging

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from tg_manager.api import (
    FieldError,
    ImportAllRequest,
    ImportAllResult,
    ImportRequest,
    ImportResult,
    OverrideInfo,
    SaveRequest,
    SaveResult,
    SectionChanges,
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
from tg_manager.config_transfer import ExportContent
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

    # Before the /{key:path} routes, which would match these paths too.

    @router.get("/export")
    async def export_all(content: ExportContent = "changes") -> PlainTextResponse:  # pyright: ignore[reportUnusedFunction]
        text = manager.transfer.export_all(list(manager.sections.values()), content=content)
        return _download(text, "tgame-settings")

    @router.post("/import", responses={409: {}, 422: {}})
    async def import_all(request: ImportAllRequest) -> ImportAllResult:  # pyright: ignore[reportUnusedFunction]
        try:
            preview = manager.transfer.import_all(manager.sections, request.text, request.mode)
            if request.apply:
                # In a thread: the save builds a whole system from a copy of the config.
                await asyncio.to_thread(
                    manager.transfer.save_all, preview, request.versions, manager.check_config
                )
        except StaleVersionError as error:
            raise ApiProblem(409, f"{error}. Import the file again.") from None
        except SaveRejectedError as error:
            raise _rejected(error) from None
        sections = [
            SectionChanges(
                key=s.view.section.key,
                title=s.view.section.title,
                changed=[list(p) for p in s.changed],
                warnings=s.warnings,
                version=s.view.version,
            )
            for s in preview.sections
        ]
        if request.apply and any(s.changed for s in sections):
            logger.info(
                "Imported settings into %s", ", ".join(s.key for s in sections if s.changed)
            )
            manager.config_saved()
        return ImportAllResult(sections=sections, warnings=preview.warnings, applied=request.apply)

    @router.get("/{key:path}/export")
    async def export_section(key: str, content: ExportContent = "changes") -> PlainTextResponse:  # pyright: ignore[reportUnusedFunction]
        return _download(manager.transfer.export(section_of(key), content=content), key)

    @router.post("/{key:path}/import", responses={422: {}})
    async def import_section(key: str, request: ImportRequest) -> ImportResult:  # pyright: ignore[reportUnusedFunction]
        try:
            result = manager.transfer.import_section(section_of(key), request.text, request.mode)
        except SaveRejectedError as error:
            raise _rejected(error) from None
        return ImportResult(
            value=result.value,
            replace=result.replace,
            changed=[list(p) for p in result.changed],
            warnings=result.warnings,
        )

    @router.get("/{key:path}")
    async def read_section(key: str) -> SectionDetails:  # pyright: ignore[reportUnusedFunction]
        return SectionDetails.model_validate(_details(manager.editor.view(section_of(key))))

    @router.put("/{key:path}", responses={409: {}, 422: {}})
    async def save_section(key: str, request: SaveRequest) -> SaveResult:  # pyright: ignore[reportUnusedFunction]
        section = section_of(key)
        try:
            changed = manager.editor.save(
                section,
                request.value,
                version=request.version,
                check=manager.check_config,
                replace=request.replace,
            )
        except StaleVersionError as error:
            raise ApiProblem(409, f"{error}. Reload the section.") from None
        except SaveRejectedError as error:
            raise _rejected(error) from None
        if changed or request.replace:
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


def _rejected(error: SaveRejectedError) -> ApiProblem:
    errors = [FieldError(path=list(path), message=text) for path, text in error.errors]
    return ApiProblem(422, str(error), errors)


def _download(text: str, name: str) -> PlainTextResponse:
    filename = f"{name.replace('/', '-')}.toml"
    return PlainTextResponse(
        text,
        media_type="application/toml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _dotted(path: ConfigPath) -> str:
    return ".".join(str(part) for part in path)
