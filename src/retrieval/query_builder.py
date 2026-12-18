"""Elasticsearch candidate queries for variants A and B."""

CANDIDATE_LIMIT = 500
RESULT_FIELDS = ["id", "title", "content", "date", "geopoint"]


def validate_variant(variant: str) -> None:
    if variant not in ("A", "B"):
        raise ValueError("SCRUMIR-17 supports only variants A and B")


def bm25_query(text: str) -> dict:
    return {"multi_match": {"query": text, "fields": ["title^3", "content^1"]}}


def build_search_query(query: dict, variant: str) -> dict:
    """Build the lexical candidate request shared by A/B from an analyzed query.

    B also executes build_semantic_query separately. Combining both streams in
    one ES request would not enforce the separate 500-document candidate caps.
    Time and place never filter either of these variants.
    """
    validate_variant(variant)
    text = query.get("text", "").strip()
    return {
        "size": CANDIDATE_LIMIT if text else 0,
        "query": bm25_query(text) if text else {"match_none": {}},
        "_source": RESULT_FIELDS + (["content_vector"] if variant == "B" else []),
        "sort": [
            {"_score": "desc"},
            {"date": {"order": "desc", "missing": "_last"}},
            {"_script": {
                "type": "number", "order": "asc",
                "script": {"source": "Long.parseLong(doc['id'].value)"},
            }},
        ],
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
