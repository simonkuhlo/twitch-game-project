"""Starting and stopping: ``/api/state``, ``/api/system/*``, ``/api/services/*``."""

from typing import Literal

from fastapi import APIRouter

from tg_manager.api import StateSnapshot
from tg_manager.manager import Manager, NoSystemError
from tg_manager.web.errors import ApiProblem
from tg_runtime import UnknownServiceError


def system_router(manager: Manager) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/state")
    async def state() -> StateSnapshot:  # pyright: ignore[reportUnusedFunction]
        return manager.snapshot()

    @router.post("/system/{action}")
    async def system(action: Literal["start", "stop", "restart"]) -> StateSnapshot:  # pyright: ignore[reportUnusedFunction]
        match action:
            case "start":
                await manager.start_system()
            case "stop":
                await manager.stop_system("Stop in the manager UI")
            case "restart":
                await manager.restart_system("Restart in the manager UI")
        return manager.snapshot()

    @router.post("/services/{name}/{action}")
    async def service(name: str, action: Literal["start", "stop"]) -> StateSnapshot:  # pyright: ignore[reportUnusedFunction]
        try:
            if action == "start":
                await manager.start_service(name)
            else:
                await manager.stop_service(name)
        except UnknownServiceError:
            raise ApiProblem(404, f"No service named {name!r}") from None
        except NoSystemError as error:
            raise ApiProblem(409, str(error)) from None
        return manager.snapshot()

    return router
