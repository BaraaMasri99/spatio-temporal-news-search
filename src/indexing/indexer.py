"""Explicit local rebuild: python -m src.indexing.indexer --rebuild"""

import argparse
from collections import Counter
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv
from elasticsearch import Elasticsearch, helpers

from src.extraction import geocoder
from src.extraction.embeddings import embed_articles
from src.extraction.geographical import extract_georeferences
from src.extraction.temporal import extract_article_temporal
from src.indexing.geopoint import select_geopoint
from src.parsing.reuters_parser import RAW_DIR, new_stats, parse_reuters

INDEX = "reuters21578"
EXPECTED = 21578
BATCH_SIZE = 1000
MAPPING = Path(__file__).with_name("mapping.json")
LOG_DIR = Path("data/processed/indexing")


def _client():
    """
    Open the Elasticsearch client only for the agreed local endpoint. Rebuild deletes an
    index, so remote endpoints must be refused.
    """
    load_dotenv()
    url = os.getenv("ELASTICSEARCH_URL", "").rstrip("/")
    if url != "http://127.0.0.1:9200":
        raise ValueError("Expected the project's local ELASTICSEARCH_URL on 127.0.0.1:9200")
    return Elasticsearch(url, request_timeout=120, max_retries=0)


def _check_server(client):
    """
    Verify the expected Docker Elasticsearch version, cluster and single-node health
    before a rebuild can proceed.
    """
    info = client.info()
    version = info["version"]
    if (version["number"] != "8.19.26" or version["build_type"] != "docker"
            or info["cluster_name"] != "docker-cluster"):
        raise RuntimeError("Expected local Docker Elasticsearch 8.19.26")
    health = client.cluster.health()
    if health["number_of_nodes"] != 1 or health["status"] not in ("green", "yellow"):
        raise RuntimeError("Expected a healthy single-node cluster")


def _check_inputs(raw_dir):
    """
    Validate the 22 corpus files, unique IDs, dates, gazetteer checksum and actual model
    loading before replacing the index. Return parser statistics for the final rebuild
    report.
    """
    expected = {f"reut2-{i:03}.sgm" for i in range(22)}
    if {p.name for p in raw_dir.glob("reut2-*.sgm")} != expected:
        raise ValueError("Expected reut2-000.sgm through reut2-021.sgm")
    stats = new_stats()
    # Preflight scans the raw corpus before deletion so a missing or damaged input cannot erase a valid index.
    ids = {a["id"] for a in parse_reuters(raw_dir, stats)}
    if stats["articles"] != EXPECTED or len(ids) != EXPECTED or "" in ids or stats["missing_date"]:
        raise ValueError("Expected 21,578 articles with unique nonempty IDs and publication dates")

    info = json.loads(geocoder.GAZETTEER_INFO.read_text(encoding="utf-8"))
    with geocoder.GAZETTEER.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != info["gazetteer_sha256"]:
            raise ValueError("GeoNames checksum mismatch")
    # Exercise the installed models and the offline country table before deletion.
    sample = {"title": "", "content": "News from Brazil.", "dateline": ""}
    list(extract_georeferences([sample]))
    select_geopoint({"places": ["brazil"]})
    embed_articles([sample])
    return stats


def _recreate(client, index_name, definition):
    """
    Replace only the approved Reuters index with the supplied mapping/settings. Reject
    aliases, aliased indexes and data streams before any deletion.
    """
    if index_name != INDEX:
        raise ValueError(f"Only {INDEX} may be rebuilt")
    _check_server(client)
    if client.indices.exists(index=INDEX):
        existing = client.indices.get(index=INDEX)
        if set(existing) != {INDEX} or existing[INDEX].get("aliases") or existing[INDEX].get("data_stream"):
            raise ValueError("Refusing to replace an alias, aliased index or data stream")
        client.indices.delete(index=INDEX)
    client.indices.create(index=INDEX, **definition)


def _batches(articles, size):
    """Yield bounded lists from an article iterator using the handout's permitted bulk size range."""
    if not 500 <= size <= 2000:
        raise ValueError("Bulk size must be 500 to 2000")
    stream = iter(articles)
    while batch := list(islice(stream, size)):
        yield batch


def _documents(batch, counts):
    # The geographical extractor receives no Reuters labels.
    """
    Enrich a batch in article order with temporal expressions, georeferences,
    representative geopoints and embeddings. Update coverage statistics and omit vectors
    for blank articles.
    """
    texts = [{k: a[k] for k in ("title", "content", "dateline")} for a in batch]
    references = list(extract_georeferences(texts))
    vectors, truncated = embed_articles(batch)
    # Batch outputs must align one-to-one with articles; otherwise enrichment could attach to the wrong ID.
    if len(references) != len(batch) or len(vectors) != len(batch):
        raise ValueError("Georeference or embedding batch length mismatch")
    counts["truncated"] += truncated
    documents = []
    for article, refs, vector in zip(batch, references, vectors, strict=True):
        doc = dict(article, temporal_expressions=extract_article_temporal(article), georeferences=refs)
        point, source = select_geopoint(doc)
        doc.update(geopoint=point, geopoint_source=source)
        counts[source or "missing_geopoint"] += 1
        if source != "dateline" and article["content"].strip():
            counts["body_ner_passes"] += 1
        if vector is not None:
            doc["content_vector"] = vector
            counts["with_embedding"] += 1
        else:
            counts["without_embedding"] += 1
        documents.append(doc)
    return documents


def _populate(client, index, articles, expected, failures, batch_size=BATCH_SIZE):
    """
    Bulk index enriched articles, log each failed action and collect progress counts.
    Refresh the target index and return both attempted and independently observed
    counts.
    """
    counts = Counter(indexed=0, failed=0, batches=0, missing_geopoint=0,
                     dateline=0, body=0, places_centroid=0, body_ner_passes=0,
                     with_embedding=0, without_embedding=0, truncated=0)
    seen = set()
    started = perf_counter()
    for batch in _batches(articles, batch_size):
        for article in batch:
            key = article["id"]
            if not isinstance(key, str) or not key or key in seen:
                raise ValueError(f"Missing or duplicate article ID: {key!r}")
            seen.add(key)
        docs = _documents(batch, counts)
        actions = ({"_index": index, "_id": doc["id"], "_source": doc} for doc in docs)
        # streaming_bulk exposes each item's success/failure, allowing a report even after a rejected document.
        for ok, response in helpers.streaming_bulk(client, actions, chunk_size=batch_size,
                                                   raise_on_error=False, raise_on_exception=False):
            if ok:
                counts["indexed"] += 1
            else:
                counts["failed"] += 1
                item = response["index"]
                error = item["error"]
                reason = error.get("reason", str(error)) if isinstance(error, dict) else str(error)
                failure = {"id": item["_id"], "status": item["status"], "reason": reason}
                print(json.dumps(failure), file=failures, flush=True)
        counts["batches"] += 1
        print(f"Batch {counts['batches']}: {counts['indexed']}/{expected} indexed, "
              f"{counts['failed']} failed, {perf_counter() - started:.1f}s elapsed", flush=True)

    # Refresh makes successful writes searchable before the independent Elasticsearch count.
    client.indices.refresh(index=index)
    counts["es_count"] = client.count(index=index)["count"]
    counts["unique_ids"] = len(seen)
    return dict(counts)


def _verify(counts, expected):
    """
    Reject an incomplete rebuild if any item failed or the unique IDs, indexed items and
    Elasticsearch count disagree with the expected total.
    """
    if counts["failed"] or any(counts[k] != expected for k in ("unique_ids", "indexed", "es_count")):
        raise RuntimeError(f"Incomplete rebuild: {counts}")


def build_index(raw_dir: Path, index_name: str) -> int:
    """Replace only the local Reuters index and verify every article was indexed."""
    if index_name != INDEX:
        raise ValueError(f"Only {INDEX} may be rebuilt")
    started = perf_counter()
    definition = json.loads(MAPPING.read_text(encoding="utf-8"))
    if set(definition) != {"settings", "mappings"} or not definition["mappings"]["properties"]:
        raise ValueError("Invalid mapping definition")
    with _client() as client:
        _check_server(client)
        print(f"Checking inputs for replacement of http://127.0.0.1:9200/{INDEX}", flush=True)
        stats = _check_inputs(raw_dir)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with (LOG_DIR / "failures.jsonl").open("w", encoding="utf-8") as failures:
            print(f"Rebuilding {INDEX}: delete if present, create, bulk index and refresh", flush=True)
            _recreate(client, index_name, definition)
            counts = _populate(client, INDEX, parse_reuters(raw_dir), EXPECTED, failures)
        report = {"index": INDEX, "parser": stats, **counts,
                  "runtime_seconds": round(perf_counter() - started, 2)}
        summary = json.dumps(report, indent=2)
        (LOG_DIR / "summary.json").write_text(summary + "\n", encoding="utf-8")
        print(summary)
        _verify(counts, EXPECTED)
        return counts["es_count"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", required=True,
                        help="Delete and rebuild the local reuters21578 index")
    parser.parse_args()
    build_index(RAW_DIR, INDEX)
