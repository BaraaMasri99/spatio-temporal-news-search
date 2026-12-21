"""FastAPI server for the four project services."""

import logging
from pathlib import Path
from typing import Annotated

from elastic_transport import TransportError
from elasticsearch import ApiError
from fastapi import FastAPI, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.analytics import georeferences, timeline
from src.analytics._filters import UnresolvedFilters
from src.api.schemas import (
    AutocompleteRequest, AutocompleteResponse, ErrorResponse, GeoreferencesResponse, QueryRequest,
    SearchRequest, SearchResponse, TimelineResponse,
)
from src.retrieval import autocomplete, ranking
from src.retrieval.query_analyzer import analyze_query
from src.retrieval.query_builder import active_signals


logger = logging.getLogger(__name__)
app = FastAPI(
    title="Spatio-temporal Reuters news search",
    responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse},
               500: {"model": ErrorResponse}},
)


class ApiProblem(Exception):
    """Store an API error and its warnings."""

    def __init__(self, status: int, message: str, warnings: list[str] | None = None):
        """Store the status code, error message and warnings."""
        super().__init__(message)
        self.status = status
        self.message = message
        self.warnings = warnings or []


def _error(status: int, message: str, warnings: list[str], headers=None) -> JSONResponse:
    """Return a JSON error with the status, message and warnings."""
    return JSONResponse(status_code=status, content={"error": message, "warnings": warnings}, headers=headers)


@app.exception_handler(ApiProblem)
async def api_problem_handler(request, exc: ApiProblem):
    """Convert an ApiProblem into an HTTP response."""
    return _error(exc.status, exc.message, exc.warnings)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError):
    # Do not return the invalid request body or internal validation context.
    """Return HTTP 422 for invalid request fields."""
    # Build a list of readable validation errors from field names and messages.
    problems = [f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in exc.errors()]
    return _error(422, "Invalid request: " + "; ".join(problems), [])


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc: StarletteHTTPException):
    """Keep the HTTP status and headers in the JSON error response."""
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return _error(exc.status_code, message, [], exc.headers)


@app.exception_handler(Exception)
async def unexpected_error_handler(request, exc: Exception):
    """Log unknown errors and return HTTP 500."""
    logger.error("Unexpected API error", exc_info=exc)
    return _error(500, "Internal server error", [])


def _call(service, *args, warnings=None, analytics=False, **kwargs):
    """Call a service and turn failures into API errors."""
    try:
        return service(*args, **kwargs)
    # Check the analytics-specific ValueError subclass first so unresolved input retains its warnings.
    except UnresolvedFilters as exc:
        raise ApiProblem(422, str(exc), exc.warnings) from exc
    except ValueError as exc:
        if analytics:
            raise ApiProblem(422, "Invalid analytics filters") from exc
        logger.exception("Unexpected service error")
        raise ApiProblem(500, "Internal server error", warnings) from exc
    # Translate unavailable Elasticsearch, geocoder or model dependencies into the common HTTP 503 shape.
    except (ApiError, TransportError, OSError, RuntimeError, ImportError) as exc:
        logger.warning("Required backend failed", exc_info=True)
        raise ApiProblem(503, "Required backend is unavailable", getattr(exc, "warnings", warnings)) from exc
    except KeyError as exc:
        if exc.args == ("ELASTICSEARCH_URL",):
            raise ApiProblem(503, "Elasticsearch is not configured", getattr(exc, "warnings", warnings)) from exc
        logger.exception("Unexpected service error")
        raise ApiProblem(500, "Internal server error", warnings) from exc
    except Exception as exc:
        logger.exception("Unexpected service error")
        raise ApiProblem(500, "Internal server error", warnings) from exc


def _require_usable(query: dict) -> None:
    # D accepts every possible signal. A/B can validly return no results for Q5.
    """Check that at least one query signal can be used."""
    if not active_signals(query, "D"):
        raise ApiProblem(422, "No usable text, time or place component", query["warnings"])


@app.get("/autocomplete", response_model=AutocompleteResponse)
def get_autocomplete(request: Annotated[AutocompleteRequest, Query()]):
    # Validate the q parameter through FastAPI and return distinct title suggestions with
    # the common warnings field.
    suggestions = _call(autocomplete.autocomplete, request.q)
    return {"suggestions": suggestions, "warnings": []}


@app.post("/search", response_model=SearchResponse)
def post_search(request: SearchRequest):
    # Validate and analyze the request once, reject unusable tuples, then delegate to the
    # selected retrieval variant with its result limit.
    # Convert the request into a dictionary of query fields for the analyzer.
    raw = request.model_dump(exclude={"variant", "limit"}, exclude_unset=True)
    normalized = _call(analyze_query, raw)
    _require_usable(normalized)
    return _call(ranking.search, raw, request.variant, request.limit,
                 analyzed_query=normalized, warnings=normalized["warnings"])


@app.post("/georeferences", response_model=GeoreferencesResponse)
def post_georeferences(request: QueryRequest):
    # Return the filtered nested place aggregation and warnings through the geographic service.
    return _call(georeferences.top_georeferences_with_warnings,
                 request.model_dump(exclude_unset=True), analytics=True)


@app.post("/timeline", response_model=TimelineResponse)
def post_timeline(request: QueryRequest):
    # Return the filtered daily publication histogram and warnings through the timeline service.
    return _call(timeline.daily_counts_with_warnings,
                 request.model_dump(exclude_unset=True), analytics=True)


# Keep API routes and Swagger docs above the catch-all static frontend mount.
app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[2] / "frontend", html=True), name="frontend")
