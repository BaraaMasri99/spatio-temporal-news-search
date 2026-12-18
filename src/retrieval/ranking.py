"""Candidate retrieval and reproducible A/B ranking (no time/place scoring)."""

import math
import os
from pathlib import Path

from dotenv import load_dotenv
from elasticsearch import Elasticsearch

from src.extraction.embeddings import embed_query
from src.retrieval.query_analyzer import analyze_query
from src.retrieval.query_builder import (
    bm25_query, build_search_query, build_semantic_query, validate_variant,
)

INDEX_NAME = "reuters21578"
ROOT = Path(__file__).resolve().parents[2]


def _hits(client, index_name: str, body: dict) -> list[dict]:
    """Never turn a failed or incomplete search into plausible partial results."""
    response = client.search(index=index_name, body=body, allow_partial_search_results=False)
    if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
        raise RuntimeError("Elasticsearch returned an incomplete search response")
    return response["hits"]["hits"]


def collect_candidates(client, query: dict, variant: str, index_name: str) -> tuple[dict, list[float] | None]:
    """Union permitted streams by article ID; obtain BM25 for the entire B union.

    Each value is an ES hit with a BM25 _score. A semantic-only candidate can
    still have a lexical score below the top-500 cutoff, so B rescores the union
    using the original lexical query plus an IDs filter (not new candidates).
    """
    lexical = build_search_query(query, variant)
    if not lexical["size"]:
        return {}, None
    candidates = {hit["_id"]: hit for hit in _hits(client, index_name, lexical)}
    vector = None
    if variant == "B":
        vector = embed_query(query["text"])
        if vector is None:
            raise ValueError("A nonempty query must have an embedding")
        for hit in _hits(client, index_name, build_semantic_query(vector)):
            candidates.setdefault(hit["_id"], hit)
        if candidates:
            scores = _hits(client, index_name, {
                "size": len(candidates), "_source": False,
                "query": {"bool": {
                    "filter": {"ids": {"values": list(candidates)}},
                    "should": [bm25_query(query["text"])],
                    "minimum_should_match": 0,
                }},
            })
            if {hit["_id"] for hit in scores} != set(candidates):
                raise RuntimeError("Candidate documents changed during retrieval; retry the search")
            for hit in scores:
                candidates[hit["_id"]]["_score"] = hit["_score"]
    return candidates, vector


def normalize_bm25(scores: list[float]) -> list[float]:
    """Min-max over this variant's full candidate union, including zero scores."""
    if not scores:
        return []
    low, high = min(scores), max(scores)
    if high == low:
        return [1.0 if high > 0 else 0.0] * len(scores)
    return [(score - low) / (high - low) for score in scores]


def semantic_score(vector: list[float] | None, query_vector: list[float]) -> float:
    """Exact cosine on stored vectors, also for candidates outside kNN's top 500."""
    if vector is None:
        return 0.0
    if len(vector) != len(query_vector):
        raise ValueError("Document and query vector dimensions differ")
    norm = math.sqrt(sum(x * x for x in vector) * sum(x * x for x in query_vector))
    if norm == 0:
        raise ValueError("Cosine similarity requires nonzero vectors")
    cosine = sum(x * y for x, y in zip(vector, query_vector)) / norm
    return (max(-1.0, min(1.0, cosine)) + 1.0) / 2.0


def rank_candidates(candidates: dict, query_vector: list[float] | None, variant: str) -> list[dict]:
    """Score the full union before applying the caller's result limit."""
    validate_variant(variant)
    hits = list(candidates.values())
    lexical_scores = normalize_bm25([max(0.0, hit["_score"] or 0.0) for hit in hits])
    results = []
    for hit, lexical in zip(hits, lexical_scores):
        article = hit["_source"]
        score = lexical
        if variant == "B":
            semantic = semantic_score(article.get("content_vector"), query_vector)
            # Initial contract weights .40/.30, renormalized over B's signals.
            score = (0.40 * lexical + 0.30 * semantic) / 0.70
        results.append({
            "id": hit["_id"], "title": article.get("title", ""),
            "date": article.get("date", ""),
            "snippet": " ".join(article.get("content", "").split())[:200],
            "score": score, "geopoint": article.get("geopoint"),
        })
    # Stable sorts express descending score/date, ascending numeric ID plainly.
    results.sort(key=lambda result: int(result["id"]))
    results.sort(key=lambda result: result["date"], reverse=True)
    results.sort(key=lambda result: result["score"], reverse=True)
    return results


def search(query: dict, variant: str, limit: int, *, client=None, index_name: str = INDEX_NAME) -> dict:
    """Search raw query components; optional client/index support isolated tests.

    total counts the candidate union (at most 500 for A, 1000 for B), before
    limiting results. Backend exceptions propagate for the future API layer to
    translate to HTTP 503; this module does not implement HTTP policy.
    """
    validate_variant(variant)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    normalized = analyze_query(query)
    warnings = list(normalized["warnings"])
    if not normalized["text"]:
        warnings.append(f"Variant {variant} has no usable text; its permitted signals are unavailable")
        return {"total": 0, "results": [], "warnings": warnings}

    if client is None:
        load_dotenv(ROOT / ".env")
        with Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"),
                           request_timeout=30, max_retries=0) as owned_client:
            candidates, vector = collect_candidates(owned_client, normalized, variant, index_name)
    else:
        candidates, vector = collect_candidates(client, normalized, variant, index_name)
    results = rank_candidates(candidates, vector, variant)
    return {"total": len(results), "results": results[:limit], "warnings": warnings}
