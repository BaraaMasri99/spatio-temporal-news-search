"""Count articles by publication date."""

from src.analytics._filters import aggregate

BOUNDS = {"min": "1987-02-26", "max": "1987-10-20"}


def daily_counts_with_warnings(query: dict | None) -> dict:
    """Return matching article counts for every day, including days with zero articles."""
    aggs, warnings = aggregate(query, {
        "days": {"date_histogram": {
            "field": "date", "calendar_interval": "1d", "format": "yyyy-MM-dd",
            # Include empty days and the collection's bounds even when a query matches only a few dates.
            "min_doc_count": 0, "extended_bounds": BOUNDS,
            # The hard upper bound excludes buckets beginning on that date.
            "hard_bounds": {"min": BOUNDS["min"], "max": "1987-10-21"},
            "order": {"_key": "asc"},
        }},
    })
    # Convert each Elasticsearch daily bucket into a date and document count.
    buckets = [{"date": b["key_as_string"], "count": b["doc_count"]}
               for b in aggs["days"]["buckets"]]
    return {"buckets": buckets, "warnings": warnings}


def daily_counts(query: dict | None) -> list[dict]:
    """Return only the daily counts."""
    return daily_counts_with_warnings(query)["buckets"]
