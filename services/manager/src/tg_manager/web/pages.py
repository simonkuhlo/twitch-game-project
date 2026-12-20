"""The app shell: every page path (``/``, ``/settings``, ...) answers with ``index.html``.

The browser picks the page from the path with its page registry (``static/pages.js``), so a
new page needs no route here. Paths under ``/api/`` that match no route stay a JSON 404.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from tg_manager.web.errors import ApiProblem
from tg_runtime import NO_STORE

STATIC_DIR = Path(__file__).parent / "static"


def pages_router() -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/{path:path}")
    async def shell(path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        if path == "api" or path.startswith(("api/", "static/")):
            raise ApiProblem(404, "Not found")
        return FileResponse(STATIC_DIR / "index.html", headers=NO_STORE)

    return router
