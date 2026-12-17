"""The estimation API and its demo page: the web layer over estimator.py, kept thin.

`uv run hdb-resale serve` starts it: http://127.0.0.1:8000 shows the demo page (web/),
and http://127.0.0.1:8000/docs documents the API and lets you try it. It stores no inputs (ADR-0010): each request leaves one log line of
technical facts, and errors are logged without their message, which could quote a value.
"""

import logging
import time
import traceback
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from hdb_resale.estimator import (
    CannotEstimateError,
    Estimate,
    Estimator,
    Flat,
    FormOptions,
)

logger = logging.getLogger("hdb_resale.api")


class FieldError(BaseModel):
    """What is wrong with one field of the request."""

    field: str
    message: str


class Errors(BaseModel):
    """Why a request couldn't be answered."""

    errors: list[FieldError]


def create_app(estimator: Estimator | None = None) -> FastAPI:
    """Build the app around one estimator, loaded once and kept in memory.

    Args:
        estimator: Default: the pipeline's outputs in the current folder.
    """
    estimator = estimator or Estimator.load()
    options = estimator.form_options()
    app = FastAPI(
        title="Resale Flat Check",
        description=(
            "Is the asking price in the usual range? For HDB resale flats in"
            " Singapore. Not affiliated with or endorsed by the Housing & Development"
            " Board (HDB) or any Singapore government agency. Estimates are"
            " statistical, based on past resale transactions, and are not valuations"
            " or financial advice."
        ),
    )

    @app.middleware("http")
    async def log_request(request: Request, call_next) -> Response:
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as error:
            # Where it broke, but not the message: it could quote an input
            frame = traceback.extract_tb(error.__traceback__)[-1]
            logger.error(
                "%s at %s:%s", type(error).__name__, frame.filename, frame.lineno
            )
            response = _errors(500, [FieldError(field="", message="Internal error")])
        # The matched route, never the raw URL, which holds whatever was typed
        route = request.scope.get("route")
        logger.info(
            "%s status=%d ms=%.0f location_level=%s",
            route.path if route else "unmatched",
            response.status_code,
            1000 * (time.perf_counter() - start),
            getattr(request.state, "location_level", "-"),
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, error: RequestValidationError) -> Response:
        # FastAPI's default reply quotes the value; keep the field and the reason only
        return _errors(
            422,
            [
                FieldError(
                    field=".".join(str(part) for part in e["loc"][1:]),
                    message=e["msg"],
                )
                for e in error.errors()
            ],
        )

    @app.exception_handler(CannotEstimateError)
    async def cannot_estimate(_: Request, error: CannotEstimateError) -> Response:
        return _errors(422, [FieldError(field=error.field, message=error.message)])

    # POST: the inputs travel in the body, not in the URL, which servers tend to log
    @app.post("/estimate", responses={422: {"model": Errors}})
    def estimate(flat: Flat, request: Request) -> Estimate:
        """Estimate a flat's resale price, and judge its asking price if given."""
        result = estimator.estimate(flat)
        request.state.location_level = result.location_level
        return result

    @app.get("/form-options")
    def form_options() -> FormOptions:
        """List the choices a form can offer, and the facts about the model."""
        return options

    # Last, since it answers every other address: the demo page and its files
    app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True))
    return app


def serve(host: str, port: int) -> None:
    """Run the API until stopped.

    Args:
        host: Who may connect: 127.0.0.1 for this machine only, 0.0.0.0 for anyone who
            can reach it (needed in a container, where even its host is an outsider).
        port: Port to listen on.
    """
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    # Uvicorn's own access log holds the visitor's IP address and the raw URL
    uvicorn.run(create_app(), host=host, port=port, access_log=False)


def _errors(status: int, errors: list[FieldError]) -> JSONResponse:
    return JSONResponse(Errors(errors=errors).model_dump(), status_code=status)
