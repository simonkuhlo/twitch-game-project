"""The pages: the player page's shell, the admin area's and those of the features.

- ``/``                      the page shell: login and the features' pages (``static/``)
- ``/admin``, ``/admin/*``   the admin area; the page shows what its address names
- ``/f/<feature>/api/*``     the feature's API router (``ctx.web(router=...)``)
- ``/f/<feature>/assets/*``  the feature's assets (images; the overlay's files), overrides from
                             ``assets_override_dir`` first
- ``/f/<feature>/*``         the feature's pages (``ctx.web(pages=...)``); addresses that
                             name no file show its ``index.html``
"""

import re
from collections.abc import Sequence
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from tg_runtime import NO_STORE, AssetResolver, PageFiles, WebContribution

STATIC_DIR = Path(__file__).parent / "static"
BELOW_PAGE = re.compile(r"(/(?!\.{1,2}(/|$))[\w.~%-]+)+")
"""What may follow a page's address if a login returns there: segments as the pages encode them."""


class PageLink(BaseModel):
    feature: str
    title: str
    url: str


def is_admin_page(page: str) -> bool:
    """Whether ``page`` is an address of the admin area, without a query."""
    return page == "/admin" or (
        page.startswith("/admin/") and BELOW_PAGE.fullmatch(page, len("/admin")) is not None
    )


def page_links(contributions: Sequence[WebContribution]) -> list[PageLink]:
    return [
        PageLink(feature=c.feature, title=c.title, url=f"/f/{c.feature}/")
        for c in contributions
        if c.pages_dir is not None
    ]


def may_return_to(page: str, pages: Sequence[PageLink]) -> bool:
    """Where a login may lead; anything else would make the login an open redirect."""
    if page in {"/", "/admin", *(p.url for p in pages)}:
        return True
    return any(
        page.startswith(start) and BELOW_PAGE.fullmatch(page, len(start)) is not None
        for start in ("/admin", *(p.url.rstrip("/") for p in pages))
    )


def shell_router() -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/")
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "index.html", headers=NO_STORE)

    @router.get("/admin/{path:path}")
    @router.get("/admin")
    async def admin_page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "admin.html", headers=NO_STORE)

    return router


def add_feature_pages(
    app: FastAPI, contributions: Sequence[WebContribution], assets_override_dir: Path | None
) -> None:
    """Takes the app and not a router, because the pages are mounted."""
    asset_dirs = {c.feature: c.assets_dir for c in contributions if c.assets_dir is not None}
    served = {c.feature: c.served_folders for c in contributions}
    assets = AssetResolver(asset_dirs, assets_override_dir, served)

    @app.get("/f/{feature}/assets/{path:path}", include_in_schema=False)
    async def feature_asset(feature: str, path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        file = assets.resolve(feature, path)
        if file is None:
            raise HTTPException(status_code=404)
        return FileResponse(file, headers=NO_STORE)  # overrides show up on next load

    for contribution in contributions:
        prefix = f"/f/{contribution.feature}"
        if contribution.router is not None:
            app.include_router(contribution.router, prefix=f"{prefix}/api")
        # Routes match in order: the API and the assets before the pages' catch-all mount.
        if contribution.pages_dir is not None:
            app.mount(prefix, PageFiles(contribution.pages_dir))
