"""Normalize the shared text, time, and place query."""

from datetime import date

from src.extraction.geocoder import geocode_query_place
from src.extraction.temporal import normalize_query_time


def analyze_query(query: dict) -> dict:
    """Clean the text, time and place fields. Resolve dates and locations, and warn about unknown values."""
    if not isinstance(query, dict):
        raise ValueError("query must be a dictionary")

    # The same normalized tuple drives retrieval and analytics; omitted fields are valid empty strings.
    result = {}
    for field in ("text", "time", "place"):
        value = query.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"{field} must be a string")
        # Remove extra spaces while keeping the user's words.
        result[field] = " ".join(value.split())

    reference_date = query.get("reference_date")
    if "reference_date" in query:
        try:
            # Check both the calendar date and its exact YYYY-MM-DD format.
            if date.fromisoformat(reference_date).isoformat() != reference_date:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("reference_date must be a valid YYYY-MM-DD date") from None

    # Keep missing/unresolved signals as None; warnings distinguish failed resolution from omitted input.
    result.update(time_range=None, place_location=None, warnings=[])
    time = result["time"]
    if time:
        # If there is no reference date, use 1987-10-20.
        result["time_range"] = normalize_query_time(time, reference_date)
        if result["time_range"] is None:
            result["warnings"].append(f"Unresolved time: {time}")

    place = result["place"]
    if place:
        location = geocode_query_place(place)
        if location is None:
            result["warnings"].append(f"Unresolved place: {place}")
        else:
            # Keep only coordinates, which are the input to spatial ranking.
            result["place_location"] = {"lat": location["lat"], "lon": location["lon"]}

    return result
