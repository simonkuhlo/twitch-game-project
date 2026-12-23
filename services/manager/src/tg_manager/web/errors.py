"""One shape for every error response: :class:`~tg_manager.api.ApiError`."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from tg_manager.api import ApiError, FieldError
from tg_manager.config_editor import SaveRejectedError


class ApiProblem(Exception):
    """Raise in a route to answer with ``status`` and an :class:`ApiError` body."""

    def __init__(self, status: int, detail: str, errors: list[FieldError] | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.body = ApiError(detail=detail, errors=errors or [])


def rejected(error: SaveRejectedError) -> ApiProblem:
    """The answer to a save that was refused."""
    errors = [FieldError(path=list(path), message=text) for path, text in error.errors]
    return ApiProblem(422, str(error), errors)


def _respond(status: int, body: ApiError) -> JSONResponse:
    return JSONResponse(body.model_dump(mode="json"), status_code=status)


def install_error_handlers(app: FastAPI) -> None:
    async def problem(_: Request, error: Exception) -> JSONResponse:
        assert isinstance(error, ApiProblem)
        return _respond(error.status, error.body)

    async def http(_: Request, error: Exception) -> JSONResponse:
        assert isinstance(error, HTTPException)
        return _respond(error.status_code, ApiError(detail=str(error.detail)))

    async def invalid(_: Request, error: Exception) -> JSONResponse:
        assert isinstance(error, RequestValidationError)
        errors = [
            FieldError(path=[p for p in e["loc"] if isinstance(p, str | int)], message=e["msg"])
            for e in error.errors()
        ]
        return _respond(422, ApiError(detail="Invalid request", errors=errors))

    app.add_exception_handler(ApiProblem, problem)
    app.add_exception_handler(HTTPException, http)
    app.add_exception_handler(RequestValidationError, invalid)
