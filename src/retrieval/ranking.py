"""Independent candidate retrieval and reproducible A–D ranking."""

from datetime import date, datetime
import math
import os
from pathlib import Path

from dotenv import load_dotenv
from elasticsearch import Elasticsearch

from src.extraction.embeddings import embed_query
from src.retrieval.query_analyzer import analyze_query
from src.retrieval.query_builder import (
    active_signals, bm25_query, build_search_query, build_semantic_query,
    build_spatial_query, build_temporal_query, validate_variant,
)

INDEX_NAME = "reuters21578"
ROOT = Path(__file__).resolve().parents[2]
# Initial experimental contract: tune using separate training judgments before freezing evaluation.
WEIGHTS = {"bm25": 0.40, "semantic": 0.30, "temporal": 0.15, "spatial": 0.15}
TEMPORAL_SCALE = 7.0  # days
SPATIAL_SCALE = 500.0  # km
EARTH_RADIUS_KM = 6371.0088


def _hits(client, index_name: str, body: dict) -> list[dict]:
    """Never turn a failed or incomplete search into plausible partial results."""
    response = client.search(index=index_name, body=body, allow_partial_search_results=False)
    if response.get("timed_out") or response.get("_shards", {}).get("failed", 0):
        raise RuntimeError("Elasticsearch returned an incomplete search response")
    return response["hits"]["hits"]


def collect_candidates(client, query: dict, variant: str, index_name: str) -> tuple[dict, list[float] | None]:
    """Union permitted streams by article ID and obtain BM25 for the entire union.

    Takes a client, analyzed query, variant and index name; returns an ID-keyed
    candidate dictionary and the query vector when semantic scoring is active.
    When BM25 is active, each hit has a BM25 _score. Candidates from other
    streams may have lexical scores below the top-500 cutoff, so hybrid
    variants rescore the union using the original lexical query and IDs filter.
    """
    signals = active_signals(query, variant)
    candidates = {}
    vector = None
    # Retrieve each permitted signal independently so the compared variants remain fair.
    if "bm25" in signals:
        for hit in _hits(client, index_name, build_search_query(query, variant)):
            candidates[hit["_id"]] = hit
    # Merge by ID; setdefault keeps the first encountered hit when streams overlap.
    if "semantic" in signals:
        vector = embed_query(query["text"])
        if vector is None:
            raise ValueError("A nonempty query must have an embedding")
        for hit in _hits(client, index_name, build_semantic_query(vector)):
            candidates.setdefault(hit["_id"], hit)
    if "temporal" in signals:
        for hit in _hits(client, index_name, build_temporal_query(query["time_range"], "semantic" in signals)):
            candidates.setdefault(hit["_id"], hit)
    if "spatial" in signals:
        for hit in _hits(client, index_name, build_spatial_query(query["place_location"], "semantic" in signals)):
            candidates.setdefault(hit["_id"], hit)

    # Candidates found only by other streams still need their actual BM25 score, which may be zero.
    if "bm25" in signals and len(signals) > 1 and candidates:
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
    # Scale the lexical scores to [0, 1] over this variant's union before combining signals.
    return [(score - low) / (high - low) for score in scores]


def semantic_score(vector: list[float] | None, query_vector: list[float]) -> float:
    """Exact cosine on stored vectors, also for candidates outside kNN's top 500."""
    if vector is None:
        return 0.0
    if len(vector) != len(query_vector):
        raise ValueError("Document and query vector dimensions differ")
    # Cosine is dot product divided by the two Euclidean lengths; rescale [-1, 1] to [0, 1].
    norm = math.sqrt(sum(x * x for x in vector) * sum(x * x for x in query_vector))
    if norm == 0:
        raise ValueError("Cosine similarity requires nonzero vectors")
    cosine = sum(x * y for x, y in zip(vector, query_vector)) / norm
    return (max(-1.0, min(1.0, cosine)) + 1.0) / 2.0


def temporal_distance(publication: str | None, time_range: dict) -> int | None:
    """Calendar days to the nearest inclusive bound, or zero within the range."""
    try:
        day = datetime.fromisoformat(publication).date()
    except (TypeError, ValueError):
        return None
    start = date.fromisoformat(time_range["start"])
    end = date.fromisoformat(time_range["end"])
    # A date inside the range has distance zero; outside, only the nearest boundary matters.
    return max(0, (start - day).days, (day - end).days)


def geographic_distance(point: dict | None, location: dict) -> float | None:
    """Haversine great-circle distance in km, or None for an invalid geopoint."""
    if not isinstance(point, dict):
        return None
    lat, lon = point.get("lat"), point.get("lon")
    if type(lat) not in (int, float) or type(lon) not in (int, float):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    # Haversine uses radians on a sphere; clamp round-off before asin to keep the distance finite.
    lat1, lat2 = math.radians(lat), math.radians(location["lat"])
    delta_lat = lat2 - lat1
    delta_lon = math.radians(location["lon"] - lon)
    a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(max(0.0, min(1.0, a))))


def gaussian_score(distance: float | None, scale: float) -> float:
    """The handout's Gaussian decay; an unavailable document field scores zero."""
    if distance is None:
        return 0.0
    # At distance zero the score is 1; at one scale it is exp(-0.5), then falls gradually toward 0.
    return math.exp(-0.5 * (distance / scale) ** 2)


def rank_candidates(candidates: dict, query_vector: list[float] | None, variant: str,
                    *, query: dict | None = None) -> list[dict]:
    """Score the full candidate union from an analyzed query and optional query vector.

    Return sorted display results with a weighted score. Normalize and score only
    the variant's active signals before the caller limits the result list.
    """
    validate_variant(variant)
    if query is None:
        # Preserve the SCRUMIR-17 direct A/B ranking helper calls.
        if variant in ("C", "D"):
            raise ValueError("C/D ranking requires the analyzed query")
        signals = ["bm25", "semantic"] if variant == "B" else ["bm25"]
    else:
        signals = active_signals(query, variant)
    if not signals:
        return []
    hits = list(candidates.values())
    lexical_scores = (normalize_bm25([max(0.0, hit["_score"] or 0.0) for hit in hits])
                      if "bm25" in signals else [0.0] * len(hits))
    # Renormalize the active query weights to sum to one. Missing article fields score zero.
    weight_total = sum(WEIGHTS[signal] for signal in signals)
    results = []
    for hit, lexical in zip(hits, lexical_scores):
        article = hit["_source"]
        scores = {"bm25": lexical}
        if "semantic" in signals:
            scores["semantic"] = semantic_score(article.get("content_vector"), query_vector)
        if "temporal" in signals:
            distance = temporal_distance(article.get("date"), query["time_range"])
            scores["temporal"] = gaussian_score(distance, TEMPORAL_SCALE)
        if "spatial" in signals:
            distance = geographic_distance(article.get("geopoint"), query["place_location"])
            scores["spatial"] = gaussian_score(distance, SPATIAL_SCALE)
        score = (scores[signals[0]] if len(signals) == 1 else
                 sum(WEIGHTS[signal] * scores[signal] for signal in signals) / weight_total)
        results.append({
            "id": hit["_id"], "title": article.get("title", ""),
            "date": article.get("date") or "",
            "snippet": " ".join(article.get("content", "").split())[:200],
            "score": score, "geopoint": article.get("geopoint"),
        })
    # Stable sorts express descending score/date, ascending numeric ID plainly.
    results.sort(key=lambda result: int(result["id"]))
    results.sort(key=lambda result: result["date"], reverse=True)
    results.sort(key=lambda result: result["score"], reverse=True)
    return results


def search(query: dict, variant: str, limit: int, *, client=None, index_name: str = INDEX_NAME,
           analyzed_query: dict | None = None) -> dict:
    """Search raw query components; optional client/index support isolated tests.

    total counts the candidate union (at most 500 per permitted stream), before
    limiting results. Backend exceptions propagate for the API layer to
    translate to HTTP 503; this module does not implement HTTP policy.
    The API may supply its already validated analyzer result to avoid resolving
    the same time/place components twice.
    """
    validate_variant(variant)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    normalized = analyze_query(query) if analyzed_query is None else analyzed_query
    warnings = list(normalized["warnings"])
    if not active_signals(normalized, variant):
        if variant in ("A", "B"):
            warnings.append(f"Variant {variant} has no usable text; its permitted signals are unavailable")
        else:
            warnings.append(f"Variant {variant} has no usable query signals")
        return {"total": 0, "results": [], "warnings": warnings}

    if client is None:
        load_dotenv(ROOT / ".env")
        with Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"),
                           request_timeout=30, max_retries=0) as owned_client:
            candidates, vector = collect_candidates(owned_client, normalized, variant, index_name)
    else:
        candidates, vector = collect_candidates(client, normalized, variant, index_name)
    results = rank_candidates(candidates, vector, variant, query=normalized)
    return {"total": len(results), "results": results[:limit], "warnings": warnings}
