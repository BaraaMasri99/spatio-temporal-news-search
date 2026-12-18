"""Request and response models for the four services in AGENTS.md."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.extraction.temporal import DEFAULT_QUERY_REFERENCE


class AutocompleteRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    q: str = Field(description="Title prefix")


class QueryRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    text: str = ""
    time: str = ""
    place: str = ""


class SearchRequest(QueryRequest):
    variant: Literal["A", "B", "C", "D"] = "D"
    limit: int = Field(default=10, ge=1, le=100)
    reference_date: str = DEFAULT_QUERY_REFERENCE

    @field_validator("reference_date")
    @classmethod
    def valid_reference_date(cls, value: str) -> str:
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
        raise ValueError("reference_date must be a valid YYYY-MM-DD date")


class GeoPoint(BaseModel):
    lat: float
    lon: float


class AutocompleteResponse(BaseModel):
    suggestions: list[str] = Field(max_length=10)
    warnings: list[str]


class SearchResult(BaseModel):
    id: str
    title: str
    date: str
    snippet: str
    score: float
    geopoint: GeoPoint | None


class SearchResponse(BaseModel):
    total: int = Field(ge=0)
    results: list[SearchResult] = Field(max_length=100)
    warnings: list[str]


class PlaceCount(BaseModel):
    name: str
    count: int = Field(ge=0)
    location: GeoPoint


class GeoreferencesResponse(BaseModel):
    places: list[PlaceCount] = Field(max_length=10)
    warnings: list[str]


class DailyBucket(BaseModel):
    date: str
    count: int = Field(ge=0)


class TimelineResponse(BaseModel):
    buckets: list[DailyBucket]
    warnings: list[str]


class ErrorResponse(BaseModel):
    error: str
    warnings: list[str]
