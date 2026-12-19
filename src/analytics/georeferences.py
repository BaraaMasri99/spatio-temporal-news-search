"""Top extracted surface names and a separate Reuters label comparison."""

from src.analytics._filters import aggregate


def top_georeferences_with_warnings(query: dict | None) -> dict:
    """Count each parent once per name. Coordinates average all matching mentions."""
    # Nested aggregation groups mention objects. reverse_nested counts distinct parent articles per name.
    aggs, warnings = aggregate(query, {
        "mentions": {
            "nested": {"path": "georeferences"},
            "aggs": {
                "names": {
                    "terms": {
                        "field": "georeferences.text", "size": 10,
                        # Rank by parent-document frequency, since repeated mentions in one article are not extra documents.
                        "order": [{"articles": "desc"}, {"_key": "asc"}],
                    },
                    "aggs": {
                        "articles": {"reverse_nested": {}},
                        "center": {"geo_centroid": {"field": "georeferences.location"}},
                    },
                },
            },
        },
    })
    places = [
        {"name": bucket["key"], "count": bucket["articles"]["doc_count"],
         "location": bucket["center"]["location"]}
        for bucket in aggs["mentions"]["names"]["buckets"]
    ]
    return {"places": places, "warnings": warnings}


def top_georeferences(query: dict | None) -> list[dict]:
    """
    Return just the top-place list for the agreed Python interface; the HTTP wrapper
    also includes warnings.
    """
    return top_georeferences_with_warnings(query)["places"]


def top_reuters_places() -> list[dict]:
    """Whole-index comparison only. PLACES is already on the parent article."""
    aggs, _ = aggregate(None, {
        "labels": {"terms": {"field": "places", "size": 10,
                             "order": [{"_count": "desc"}, {"_key": "asc"}]}},
    })
    return [{"label": b["key"], "count": b["doc_count"]} for b in aggs["labels"]["buckets"]]
