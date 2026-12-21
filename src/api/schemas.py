"""Request and response models for the four services in AGENTS.md."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.extraction.temporal import DEFAULT_QUERY_REFERENCE


class AutocompleteRequest(BaseModel):
    # Strict query-string model for the title prefix; unexpected fields are rejected.
    model_config = ConfigDict(strict=True, extra="forbid")

    q: str = Field(description="Title prefix")


class QueryRequest(BaseModel):
    # The shared optional what/when/where strings used by both analytics and retrieval.
    model_config = ConfigDict(strict=True, extra="forbid")

    text: str = ""
    time: str = ""
    place: str = ""


class SearchRequest(QueryRequest):
    # Add the variant, result limit and reference date to the query.
    variant: Literal["A", "B", "C", "D"] = "D"
    limit: int = Field(default=10, ge=1, le=100)
    reference_date: str = DEFAULT_QUERY_REFERENCE

    # Run the custom date check when Pydantic validates a search request.
    @field_validator("reference_date")
    @classmethod
    def valid_reference_date(cls, value: str) -> str:
        """Check that the reference date is a real YYYY-MM-DD date."""
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
        raise ValueError("reference_date must be a valid YYYY-MM-DD date")


class GeoPoint(BaseModel):
    # Latitude and longitude pair shared by result and map response models.
    lat: float
    lon: float


class AutocompleteResponse(BaseModel):
    # Up to ten title strings and the common warnings array.
    suggestions: list[str] = Field(max_length=10)
    warnings: list[str]


class SearchResult(BaseModel):
    # One ranked article with source ID, display fields, final score and optional representative point.
    id: str
    title: str
    date: str
    snippet: str
    score: float
    geopoint: GeoPoint | None


class SearchResponse(BaseModel):
    # Candidate-union count before limiting, ranked results and analyzer/variant warnings.
    total: int = Field(ge=0)
    results: list[SearchResult] = Field(max_length=100)
    warnings: list[str]


class PlaceCount(BaseModel):
    # One extracted surface-name bucket with distinct parent count and centroid location.
    name: str
    count: int = Field(ge=0)
    location: GeoPoint


class GeoreferencesResponse(BaseModel):
    # Map-ready place buckets and warnings for the requested filters.
    places: list[PlaceCount] = Field(max_length=10)
    warnings: list[str]


class DailyBucket(BaseModel):
    # Publication day and number of matching parent articles.
    date: str
    count: int = Field(ge=0)


class TimelineResponse(BaseModel):
    # Daily publication buckets, including zero days, and filter warnings.
    buckets: list[DailyBucket]
    warnings: list[str]


class ErrorResponse(BaseModel):
    # Common safe HTTP error body used by the exception handlers and OpenAPI documentation.
    error: str
    warnings: list[str]
