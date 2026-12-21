"""Count the most mentioned places and compare them with Reuters country labels."""

from src.analytics._filters import aggregate


def top_georeferences_with_warnings(query: dict | None) -> dict:
    """Count each article once per place name and average the mention coordinates."""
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
                        # Calculate the average coordinates for all mentions of this name.
                        "center": {"geo_centroid": {"field": "georeferences.location"}},
                    },
                },
            },
        },
    })
    # Create one display row for each place bucket.
    places = [
        {"name": bucket["key"], "count": bucket["articles"]["doc_count"],
         "location": bucket["center"]["location"]}
        for bucket in aggs["mentions"]["names"]["buckets"]
    ]
    return {"places": places, "warnings": warnings}


def top_georeferences(query: dict | None) -> list[dict]:
    """Return only the list of top places."""
    return top_georeferences_with_warnings(query)["places"]


def top_reuters_places() -> list[dict]:
    """Count the original Reuters PLACES labels for comparison."""
    aggs, _ = aggregate(None, {
        "labels": {"terms": {"field": "places", "size": 10,
                             "order": [{"_count": "desc"}, {"_key": "asc"}]}},
    })
    # Convert the separate Reuters label counts into display rows.
    return [{"label": b["key"], "count": b["doc_count"]} for b in aggs["labels"]["buckets"]]
