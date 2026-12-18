"""Daily publication counts across the entire Reuters collection interval."""

from src.analytics._filters import aggregate

BOUNDS = {"min": "1987-02-26", "max": "1987-10-20"}


def daily_counts_with_warnings(query: dict | None) -> dict:
    aggs, warnings = aggregate(query, {
        "days": {"date_histogram": {
            "field": "date", "calendar_interval": "1d", "format": "yyyy-MM-dd",
            "min_doc_count": 0, "extended_bounds": BOUNDS,
            # The hard upper bound excludes buckets beginning on that date.
            "hard_bounds": {"min": BOUNDS["min"], "max": "1987-10-21"},
            "order": {"_key": "asc"},
        }},
    })
    buckets = [{"date": b["key_as_string"], "count": b["doc_count"]}
               for b in aggs["days"]["buckets"]]
    return {"buckets": buckets, "warnings": warnings}


def daily_counts(query: dict | None) -> list[dict]:
    return daily_counts_with_warnings(query)["buckets"]
