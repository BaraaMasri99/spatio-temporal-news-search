"""Build shared Elasticsearch filters for the map and timeline."""

import os

from dotenv import load_dotenv
from elastic_transport import TransportError
from elasticsearch import ApiError, Elasticsearch

from src.extraction import geocoder
from src.retrieval.query_analyzer import analyze_query

INDEX = "reuters21578"
# One encoded longitude step (360 / 2**32 degrees) also covers latitude rounding.
POINT_STEP = 360 / 2**32


class UnresolvedFilters(ValueError):
    """Raised when none of the supplied filters can be used."""

    def __init__(self, warnings: list[str]):
        """Keep the warnings for the API error response."""
        super().__init__("No supplied analytics filter could be resolved")
        self.warnings = warnings


def _place_metadata(name: str, point: dict) -> tuple[str, str | None] | None:
    """Find whether the resolved place is a country or a specific point."""
    # Get the base place name before any qualifier.
    key = geocoder.normalize_name(name.split(",", 1)[0])
    fixed = geocoder._fixed(key)
    if fixed and all(fixed[0][axis] == point[axis] for axis in ("lat", "lon")):
        target = geocoder.ALIASES.get(key, key)
        country = fixed[0]["country"]
        if target in geocoder.HISTORICAL or (country and target in geocoder._load().countries):
            return "country", country
        return "point", country

    # Different non-country feature types may share the same indexed identity.
    matches = set()
    for _, place, _ in geocoder._candidates(key):
        if (place.lat, place.lon) == (point["lat"], point["lon"]):
            mode = "country" if place.kind == "country" else "point"
            matches.add((mode, geocoder._result(place)["country"]))
    # Use the identity only when all matching entries agree.
    return matches.pop() if len(matches) == 1 else None


def _place_filter(name: str, point: dict) -> dict | None:
    """Match countries by country name and cities or regions by location and country."""
    metadata = _place_metadata(name, point)
    if metadata is None:
        return None
    mode, country = metadata
    label = {"term": {"georeferences.country": country}}
    # A country query matches any extracted mention in that country; a point query needs the same mention identity.
    if mode == "country":
        if not country:
            return None
        clause = label
    else:
        lat, lon = point["lat"], point["lon"]
        # Allow the tiny rounding difference caused by Elasticsearch storing coordinates.
        box = {"geo_bounding_box": {"georeferences.location": {
            "top": min(90, lat + POINT_STEP), "bottom": max(-90, lat - POINT_STEP),
            "left": max(-180, lon - POINT_STEP), "right": min(180, lon + POINT_STEP),
        }}}
        # Both conditions must hold on the same mention, including countryless regions.
        conditions = {"filter": [box]}
        if country:
            conditions["filter"].append(label)
        else:
            conditions["must_not"] = [{"exists": {"field": "georeferences.country"}}]
        clause = {"bool": conditions}
    # Match each place within one georeference object.
    return {"nested": {"path": "georeferences", "score_mode": "none", "query": clause}}


def build_filters(query: dict | None) -> tuple[dict, list[str]]:
    """Combine valid text, date and place filters with AND. An empty query matches all articles."""
    if isinstance(query, dict) and query.keys() - {"text", "time", "place", "reference_date"}:
        raise ValueError("Unknown analytics filter")
    normalized = analyze_query({} if query is None else query)
    warnings = normalized["warnings"]
    filters = []
    if normalized["text"]:
        # Match any analyzed term in the title or content.
        filters.append({"multi_match": {
            "query": normalized["text"], "fields": ["title", "content"], "operator": "or",
        }})
    interval = normalized["time_range"]
    if interval:
        # Include the full first and last days using the original times without a timezone.
        filters.append({"range": {"date": {
            "gte": interval["start"] + "T00:00:00", "lte": interval["end"] + "T23:59:59",
        }}})
    if normalized["place_location"]:
        place = _place_filter(normalized["place"], normalized["place_location"])
        if place is None:
            warnings.append(f"Unsupported analytics place: {normalized['place']}")
        else:
            filters.append(place)
    # Elasticsearch filter context requires all usable components and does not calculate relevance scores.
    if filters:
        return {"bool": {"filter": filters}}, warnings
    if warnings:
        raise UnresolvedFilters(warnings)
    return {"match_all": {}}, []


def aggregate(query: dict | None, aggs: dict) -> tuple[dict, list[str]]:
    """Run the aggregation and return its counts and query warnings."""
    parent_query, warnings = build_filters(query)
    try:
        load_dotenv()
        with Elasticsearch(os.environ["ELASTICSEARCH_URL"]) as client:
            # Request only aggregation results because this service needs counts.
            response = client.search(index=INDEX, query=parent_query, size=0, aggs=aggs,
                                     allow_partial_search_results=False)
        if response["timed_out"]:
            raise TimeoutError("Elasticsearch analytics timed out")
    except (ApiError, TransportError, OSError, RuntimeError, KeyError) as exc:
        # Keep the original backend exception type and carry already-resolved
        # query warnings to the API's 503 handler without analyzing twice.
        exc.warnings = warnings
        raise
    return response["aggregations"], warnings
