"""The guided setup's API: ``/api/setup`` and below (see :mod:`tg_manager.setup`)."""

from collections.abc import Generator
from contextlib import contextmanager

from fastapi import APIRouter

from tg_manager.api import (
    FallbackRequest,
    InternetCheck,
    InternetRequest,
    ObsScenesInfo,
    ObsSetupRequest,
    OverlayRequest,
    OverlayResult,
    ScenesRequest,
    SetupDetails,
    StateSnapshot,
    TwitchSetupRequest,
)
from tg_manager.config_editor import SaveRejectedError
from tg_manager.manager import Manager, NoSystemError
from tg_manager.setup import Setup, SetupError
from tg_manager.web.errors import ApiProblem, rejected
from tg_obs_gateway import (
    ObsAuthError,
    ObsPasswordNeededError,
    ObsRequestError,
    ObsScenes,
    ObsUnreachableError,
)
from tg_runtime import ConfigError, UnknownServiceError


@contextmanager
def _explained() -> Generator[None]:
    """Turns what can go wrong into an answer the streamer understands."""
    try:
        yield
    except ObsUnreachableError:
        raise ApiProblem(
            502,
            "OBS doesn't answer. Is OBS open, is the WebSocket server enabled, and is the "
            "port right?",
        ) from None
    except ObsPasswordNeededError:
        raise ApiProblem(422, "OBS asks for a password: enter the one it shows") from None
    except ObsAuthError:
        raise ApiProblem(422, "OBS rejected the password") from None
    except ObsRequestError as error:
        raise ApiProblem(502, str(error)) from None
    except SaveRejectedError as error:
        raise rejected(error) from None
    except (ConfigError, SetupError, NoSystemError) as error:
        raise ApiProblem(409, str(error)) from None
    except UnknownServiceError:
        raise ApiProblem(409, "Twitch isn't switched on") from None


def setup_router(manager: Manager) -> APIRouter:
    router = APIRouter(prefix="/api/setup")
    setup = Setup(manager)

    @router.get("")
    async def details() -> SetupDetails:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            return setup.details()

    @router.put("/obs")
    async def connect_obs(request: ObsSetupRequest) -> ObsScenesInfo:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            return _scenes(await setup.connect_obs(request))

    @router.get("/obs/scenes")
    async def scenes() -> ObsScenesInfo:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            return _scenes(await setup.scenes())

    @router.post("/obs/overlay")
    async def add_overlay(request: OverlayRequest) -> OverlayResult:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            return OverlayResult(outcome=await setup.add_overlay(request.scene, request.overlay))

    @router.put("/scenes")
    async def choose_scenes(request: ScenesRequest) -> SetupDetails:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.choose_scenes(request.scenario, request.scenes)
            return setup.details()

    @router.put("/fallback")
    async def choose_fallback(request: FallbackRequest) -> SetupDetails:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.choose_fallback(request.scenario)
            return setup.details()

    @router.put("/twitch")
    async def connect_twitch(request: TwitchSetupRequest) -> SetupDetails:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.connect_twitch(request.client_id)
            return setup.details()

    @router.post("/twitch/change-account")
    async def change_account() -> StateSnapshot:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.change_account()
            return manager.snapshot()

    @router.put("/internet")
    async def go_online(request: InternetRequest) -> SetupDetails:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.go_online(request.address)
            return setup.details()

    @router.delete("/internet")
    async def go_offline() -> SetupDetails:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.go_offline()
            return setup.details()

    @router.post("/internet/check")
    async def check_internet() -> InternetCheck:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            return await setup.check_internet()

    @router.post("/test-cue")
    async def test_cue() -> StateSnapshot:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            await setup.play_test_cue()
            return manager.snapshot()

    @router.post("/finish")
    async def finish() -> StateSnapshot:  # pyright: ignore[reportUnusedFunction]
        with _explained():
            manager.finish_setup()
            return manager.snapshot()

    return router


def _scenes(found: ObsScenes) -> ObsScenesInfo:
    return ObsScenesInfo(scenes=found.scenes, current=found.current)
