"""Domain errors, translated to HTTP responses in one place.

Services raise these instead of `HTTPException`, so business logic does not
depend on FastAPI and every module answers errors with the same JSON shape:
`{"detail": "message"}`, or `{"detail": {"message": ..., **data}}` when the
error carries data (for example the overlapping reservations of a conflict).
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    status_code = 400

    def __init__(
        self,
        message: str,
        *,
        data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.data = data
        self.headers = headers


class Invalid(AppError):
    status_code = 422


class Unauthorized(AppError):
    status_code = 401


class Forbidden(AppError):
    status_code = 403


class NotFound(AppError):
    status_code = 404


class Conflict(AppError):
    status_code = 409


class TooManyRequests(AppError):
    status_code = 429


class ServiceUnavailable(AppError):
    status_code = 503


class BadGateway(AppError):
    status_code = 502


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, error: AppError) -> JSONResponse:
        detail: object = {"message": error.message, **error.data} if error.data else error.message
        return JSONResponse({"detail": detail}, status_code=error.status_code, headers=error.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
        fields = [
            {"loc": list(item.get("loc", ())), "msg": str(item.get("msg", ""))} for item in error.errors()
        ]
        return JSONResponse(
            {
                "detail": {
                    "message": "Certaines informations sont invalides.",
                    "fields": fields,
                }
            },
            status_code=422,
        )
