# ruff: noqa: S105 - error codes that name passwords and secrets are not secrets
"""The API's one error shape: ``{"error": {"code": "<stable_code>", "message": "..."}}``.

``code`` is part of the public contract: clients branch on it, never on the message,
which is prose for people and may change. Every code is listed in :class:`Code`
(and in docs/API.md); add new ones there, and never rename or reuse one.
"""

import logging
from collections.abc import Mapping
from enum import StrEnum
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("findling.api")


class Code(StrEnum):
    # -- any endpoint -------------------------------------------------------------------
    INVALID_REQUEST = "invalid_request"  # 400: the values were understood but refused
    VALIDATION_FAILED = "validation_failed"  # 422: the body or query doesn't fit the schema
    NOT_FOUND = "not_found"  # 404
    METHOD_NOT_ALLOWED = "method_not_allowed"  # 405
    CONFLICT = "conflict"  # 409
    TOO_MANY_REQUESTS = "too_many_requests"  # 429
    INTERNAL_ERROR = "internal_error"  # 500
    UPSTREAM_ERROR = "upstream_error"  # 502: a service Findling called failed
    UNAVAILABLE = "unavailable"  # 503
    # -- access (api/auth.py) -----------------------------------------------------------
    NOT_SET_UP = "not_set_up"  # 401: the first-start wizard hasn't run
    SIGN_IN_REQUIRED = "sign_in_required"  # 401
    CSRF_FAILED = "csrf_failed"  # 403: missing X-Findling-CSRF or a foreign Origin
    OUTSIDE_OPEN_NETWORKS = "outside_open_networks"  # 403/400: no-login mode, other network
    NO_ACCOUNTS = "no_accounts"  # 404: account endpoints in no-login mode
    TOTP_ENROLLMENT_REQUIRED = "totp_enrollment_required"  # 403: admins must set up 2FA
    MISSING_PERMISSION = "missing_permission"  # 403: the scope isn't granted
    TOKEN_NOT_ALLOWED = "token_not_allowed"  # 403: only a signed-in user may do this
    # -- sign-in and accounts (api/account.py) ------------------------------------------
    HTTPS_REQUIRED = "https_required"  # 403: passwords only over HTTPS
    SETUP_CODE_REQUIRED = "setup_code_required"  # 403: needs an admin or the setup code
    WRONG_CREDENTIALS = "wrong_credentials"  # 401: user name, password or code
    TOTP_REQUIRED = "totp_required"  # 401: password right, now send the two-factor code
    THROTTLED = "throttled"  # 429: too many failed sign-ins; see Retry-After
    WRONG_PASSWORD = "wrong_password"  # 400: re-entered password is wrong
    WRONG_CODE = "wrong_code"  # 400: two-factor code doesn't match
    TOTP_ALREADY_ENABLED = "totp_already_enabled"  # 400
    # -- search, sources and setup (api/app.py) -----------------------------------------
    INDEX_NOT_READY = "index_not_ready"  # 503
    FEATURE_DISABLED = "feature_disabled"  # 404: switched off in the configuration
    WRONG_WEBHOOK_SECRET = "wrong_webhook_secret"  # 403
    ORIGINAL_UNAVAILABLE = "original_unavailable"  # 404: the service didn't hand it out
    DEFINED_IN_CONFIG = "defined_in_config"  # 409: the source is in findling.toml
    SCAN_RUNNING = "scan_running"  # 429: one network scan at a time
    PROVIDER_ERROR = "provider_error"  # 400: the OAuth provider refused


#: Code for an HTTPException raised without one (Starlette's own 404s and 405s).
_BY_STATUS = {
    400: Code.INVALID_REQUEST,
    401: Code.SIGN_IN_REQUIRED,
    404: Code.NOT_FOUND,
    405: Code.METHOD_NOT_ALLOWED,
    409: Code.CONFLICT,
    422: Code.VALIDATION_FAILED,
    429: Code.TOO_MANY_REQUESTS,
    500: Code.INTERNAL_ERROR,
    502: Code.UPSTREAM_ERROR,
    503: Code.UNAVAILABLE,
}


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorOut(BaseModel):
    """Every error response from ``/api``."""

    error: ErrorDetail


class ApiError(Exception):
    """Raise in an endpoint to answer with ``status`` and the stable ``code``."""

    def __init__(
        self,
        status: int,
        code: Code,
        message: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


def error_response(
    status: int, code: str, message: str, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    body = ErrorOut(error=ErrorDetail(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


def _validation_message(exc: RequestValidationError) -> str:
    problems = []
    for error in exc.errors():
        where = ".".join(str(part) for part in error.get("loc", ()) if part != "body")
        problems.append(f"{where}: {error.get('msg', 'invalid')}" if where else error["msg"])
    return "; ".join(problems) or "The request is invalid."


def install(app: FastAPI) -> None:
    """Answer every error, raised or not, in the one shape."""

    async def api_error(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ApiError)
        return error_response(exc.status, exc.code, exc.message, exc.headers)

    async def http_error(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, StarletteHTTPException)
        code = _BY_STATUS.get(exc.status_code, f"http_{exc.status_code}")
        message = exc.detail if isinstance(exc.detail, str) else ""
        if not message:
            message = HTTPStatus(exc.status_code).phrase
        return error_response(exc.status_code, code, message, exc.headers)

    async def validation_error(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        return error_response(422, Code.VALIDATION_FAILED, _validation_message(exc))

    async def unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", exc_info=exc)
        return error_response(500, Code.INTERNAL_ERROR, "Internal error; see the server log.")

    app.add_exception_handler(ApiError, api_error)
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, unexpected)
