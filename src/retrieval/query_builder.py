"""Independent Elasticsearch candidate queries for variants A through D."""

from datetime import date

CANDIDATE_LIMIT = 500
RESULT_FIELDS = ["id", "title", "content", "date", "geopoint"]


def validate_variant(variant: str) -> None:
    """
    Reject unsupported retrieval variant names before selecting signals or building
    Elasticsearch requests.
    """
    if variant not in ("A", "B", "C", "D"):
        raise ValueError("variant must be A, B, C or D")


def active_signals(query: dict, variant: str) -> list[str]:
    """Only resolved query components permitted by this variant."""
    validate_variant(variant)
    signals = []
    if query.get("text", "").strip():
        signals.append("bm25")
        if variant in ("B", "D"):
            signals.append("semantic")
    if variant in ("C", "D"):
        if query.get("time_range") is not None:
            signals.append("temporal")
        if query.get("place_location") is not None:
            signals.append("spatial")
    return signals


def _tie_breaks() -> list[dict]:
    """
    Return common publication-date and numeric article-ID sorts for deterministic
    candidate selection when primary scores or distances tie.
    """
    return [
        {"date": {"order": "desc", "missing": "_last"}},
        {"_script": {
            "type": "number", "order": "asc",
            "script": {"source": "Long.parseLong(doc['id'].value)"},
        }},
    ]


def bm25_query(text: str) -> dict:
    """Build the lexical multi_match clause with title weight 3 and content weight 1."""
    # Headlines often summarize the topic. The approved 3:1 boost makes headline matches count more.
    return {"multi_match": {"query": text, "fields": ["title^3", "content^1"]}}


def build_search_query(query: dict, variant: str) -> dict:
    """Build the lexical candidate request shared by all variants.

    Other permitted streams run separately with their own 500-document caps.
    """
    validate_variant(variant)
    text = query.get("text", "").strip()
    return {
        "size": CANDIDATE_LIMIT if text else 0,
        "query": bm25_query(text) if text else {"match_none": {}},
        "_source": RESULT_FIELDS + (["content_vector"] if variant in ("B", "D") else []),
        "sort": [{"_score": "desc"}, *_tie_breaks()],
    }


def build_semantic_query(vector: list[float]) -> dict:
    """Select 500 nearest vectors from the full index, without lexical filters."""
    return {
        "size": CANDIDATE_LIMIT,
        "knn": {
            "field": "content_vector", "query_vector": vector,
            "k": CANDIDATE_LIMIT, "num_candidates": CANDIDATE_LIMIT,
        },
        "_source": RESULT_FIELDS + ["content_vector"],
    }


def build_temporal_query(time_range: dict, include_vector: bool = False) -> dict:
    """Select the closest publication days to an inclusive date range."""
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
    """Select nearest representative geopoints by arc distance, without a radius cutoff."""
    return {
        "size": CANDIDATE_LIMIT,
        "query": {"exists": {"field": "geopoint"}},
        "_source": RESULT_FIELDS + (["content_vector"] if include_vector else []),
        "sort": [{"_geo_distance": {
            "geopoint": location, "order": "asc", "unit": "km", "distance_type": "arc",
        }}, *_tie_breaks()],
    }
