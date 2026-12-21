"""Independent Elasticsearch candidate queries for variants A through D."""

from datetime import date

CANDIDATE_LIMIT = 500
RESULT_FIELDS = ["id", "title", "content", "date", "geopoint"]


def validate_variant(variant: str) -> None:
    """Check that the variant is A, B, C or D."""
    if variant not in ("A", "B", "C", "D"):
        raise ValueError("variant must be A, B, C or D")


def active_signals(query: dict, variant: str) -> list[str]:
    """Return the signals that the query and variant can use."""
    validate_variant(variant)
    signals = []
    # BM25 needs text, while only B and D may use semantic matching.
    if query.get("text", "").strip():
        signals.append("bm25")
        if variant in ("B", "D"):
            signals.append("semantic")
    # Only C and D can use resolved time and place signals.
    if variant in ("C", "D"):
        if query.get("time_range") is not None:
            signals.append("temporal")
        if query.get("place_location") is not None:
            signals.append("spatial")
    return signals


def _tie_breaks() -> list[dict]:
    """Break equal scores using newest date first, then smallest numeric ID."""
    return [
        {"date": {"order": "desc", "missing": "_last"}},
        # Convert the stored string ID to a number for correct tie ordering.
        {"_script": {
            "type": "number", "order": "asc",
            "script": {"source": "Long.parseLong(doc['id'].value)"},
        }},
    ]


def bm25_query(text: str) -> dict:
    """Build a BM25 query with title weight 3 and content weight 1."""
    # Headlines often summarize the topic. The approved 3:1 boost makes headline matches count more.
    return {"multi_match": {"query": text, "fields": ["title^3", "content^1"]}}


def build_search_query(query: dict, variant: str) -> dict:
    """Build the BM25 request. Each other allowed signal has its own candidate query."""
    validate_variant(variant)
    text = query.get("text", "").strip()
    return {
        "size": CANDIDATE_LIMIT if text else 0,
        "query": bm25_query(text) if text else {"match_none": {}},
        # Return vectors only for variants that need semantic scoring.
        "_source": RESULT_FIELDS + (["content_vector"] if variant in ("B", "D") else []),
        "sort": [{"_score": "desc"}, *_tie_breaks()],
    }


def build_semantic_query(vector: list[float]) -> dict:
    """Find the 500 nearest document vectors without BM25 filters."""
    return {
        "size": CANDIDATE_LIMIT,
        # Find the nearest document vectors to the query vector.
        "knn": {
            "field": "content_vector", "query_vector": vector,
            "k": CANDIDATE_LIMIT, "num_candidates": CANDIDATE_LIMIT,
        },
        "_source": RESULT_FIELDS + ["content_vector"],
    }


def build_temporal_query(time_range: dict, include_vector: bool = False) -> dict:
    """Find the closest publication days to the requested date range."""
    # Compare calendar days rather than milliseconds so publication time cannot shift the date distance.
    epoch = date(1970, 1, 1)
    start = (date.fromisoformat(time_range["start"]) - epoch).days
    end = (date.fromisoformat(time_range["end"]) - epoch).days
    return {
        "size": CANDIDATE_LIMIT,
        "query": {"exists": {"field": "date"}},
        "_source": RESULT_FIELDS + (["content_vector"] if include_vector else []),
        # Painless distance sorting finds the nearest dates even if BM25 has no candidates.
        "sort": [{"_script": {
            "type": "number", "order": "asc",
            "script": {
                "lang": "painless",
                "source": (
                    "long day = doc['date'].value.toLocalDate().toEpochDay(); "
                    "return Math.max(0L, Math.max((long) params.start - day, day - (long) params.end));"
                ),
                "params": {"start": start, "end": end},
            },
        }}, *_tie_breaks()],
    }


def build_spatial_query(location: dict, include_vector: bool = False) -> dict:
    """Find the nearest article locations in kilometers with no distance limit."""
    return {
        "size": CANDIDATE_LIMIT,
        "query": {"exists": {"field": "geopoint"}},
        "_source": RESULT_FIELDS + (["content_vector"] if include_vector else []),
        # Sort matching documents from nearest to farthest in kilometers.
        "sort": [{"_geo_distance": {
            "geopoint": location, "order": "asc", "unit": "km", "distance_type": "arc",
        }}, *_tie_breaks()],
    }
