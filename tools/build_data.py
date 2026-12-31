"""Turn the local Elasticsearch index into small static files for the browser demo.

Run from the repository root after `python -m src.indexing.indexer --rebuild`:

    python demo/tools/build_data.py

The words, vectors, dates and places are exactly those of the real index.
"""
import gzip
import json
import math
import shutil
import struct
from collections import defaultdict
from pathlib import Path
import sys

import numpy as np
from elasticsearch import Elasticsearch, helpers

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.extraction import geocoder

INDEX = "reuters21578"
OUT = Path(__file__).resolve().parents[1] / "data"
ARTICLES_PER_FILE = 100


def field_length(length: int) -> int:
    """Lucene stores a rounded field length in one byte; BM25 uses the rounded value."""
    if length < 24:
        return length
    value = length - 24
    shift = max(0, value.bit_length() - 4)
    return 24 + ((value >> shift) << shift)


def varints(numbers) -> bytes:
    out = bytearray()
    for n in numbers:
        while n > 127:
            out.append(n & 127 | 128)
            n >>= 7
        out.append(n)
    return bytes(out)


def pack(name: str, header: dict, *blobs: bytes) -> None:
    """[length of JSON][JSON][blobs], compressed with gzip."""
    header = dict(header, blobs=[len(b) for b in blobs])
    text = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode()
    data = gzip.compress(struct.pack("<I", len(text)) + text + b"".join(blobs), 9, mtime=0)
    (OUT / name).write_bytes(data)
    print(f"{name}: {len(data) / 1e6:.2f} MB")


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_documents(docs: list[dict]) -> None:
    places, mentions = {}, []
    for doc in docs:
        row = []
        for ref in doc["georeferences"]:
            key = (ref["text"], ref["location"]["lat"], ref["location"]["lon"], ref["country"])
            row.append(places.setdefault(key, len(places)))
        mentions.append(row)
    point = lambda doc: [doc["geopoint"]["lat"], doc["geopoint"]["lon"]] if doc.get("geopoint") else 0
    pack("docs.bin.gz", {
        "ids": [int(d["id"]) for d in docs], "titles": [d["title"] for d in docs], "dates": [d["date"] for d in docs],
        "snippets": [" ".join(d["content"].split())[:200] for d in docs], "points": [point(d) for d in docs],
        "places": [list(p) for p in places], "mentions": mentions,
    })
    for start in range(0, len(docs), ARTICLES_PER_FILE):
        write_json(OUT / "articles" / f"{start // ARTICLES_PER_FILE}.json",
                   [[d["title"], d["dateline"], d["content"]] for d in docs[start:start + ARTICLES_PER_FILE]])


def build_terms(client, docs: list[dict]) -> None:
    postings = {field: defaultdict(list) for field in ("title", "content")}
    lengths = {field: np.zeros(len(docs), dtype=np.int64) for field in postings}
    for start in range(0, len(docs), 500):
        ids = [d["id"] for d in docs[start:start + 500]]
        response = client.mtermvectors(index=INDEX, ids=ids, fields=["title", "content"], positions=False,
                                       offsets=False, payloads=False, field_statistics=False)
        # The answers can come in another order, but postings need rising document numbers.
        items = {item["_id"]: item for item in response["docs"]}
        for number, id_ in enumerate(ids, start):
            for field, vector in items[id_].get("term_vectors", {}).items():
                for term, info in vector["terms"].items():
                    postings[field][term].append((number, info["term_freq"]))
                    lengths[field][number] += info["term_freq"]
    header, blobs = {}, []
    for field, terms in postings.items():
        names = sorted(terms)
        lists = []
        for name in names:
            previous = 0
            flat = []
            for number, count in terms[name]:
                flat += [number - previous, count]
                previous = number
            lists.append(varints(flat))
        used = int((lengths[field] > 0).sum())
        header[field] = {"terms": names, "counts": [len(terms[n]) for n in names], "docCount": used,
                         "average": float(lengths[field].sum() / used)}
        rounded = np.array([field_length(int(n)) for n in lengths[field]], dtype="<u2")
        blobs += [varints(len(b) for b in lists), b"".join(lists), rounded.tobytes()]
    pack("terms.bin.gz", header, *blobs)


def build_vectors(docs: list[dict]) -> None:
    vectors = np.zeros((len(docs), 384), dtype=np.float32)
    for number, doc in enumerate(docs):
        if doc.get("content_vector"):
            vectors[number] = doc["content_vector"]
    # Cosine similarity ignores the length of a vector, so each one can use the full int8 range.
    peak = np.abs(vectors).max(axis=1, keepdims=True)
    small = np.round(vectors / np.where(peak == 0, 1, peak) * 127).astype(np.int8)
    (OUT / "vectors.bin").write_bytes(small.tobytes())
    print(f"vectors.bin: {small.nbytes / 1e6:.2f} MB")


def build_places() -> None:
    gazetteer = geocoder._load()
    row = lambda p: {"id": p.id, "lat": p.lat, "lon": p.lon, "country": p.country, "admin": p.admin}
    shards = defaultdict(dict)
    for key in gazetteer.names:
        shard = "".join(ch if ch.isascii() and ch.isalnum() else "_" for ch in key.ljust(2, "_")[:2])
        shards[shard][key] = [[p.id, p.lat, p.lon, p.kind, p.country, p.admin, round(score, 6), int(main)]
                              for score, p, main in geocoder._candidates(key)]
    for name, entries in shards.items():
        write_json(OUT / "places" / f"{name}.json", entries)
    write_json(OUT / "places" / "core.json", {
        "shardNames": sorted(shards), "generic": sorted(geocoder.GENERIC), "aliases": geocoder.ALIASES,
        "states": geocoder.STATE_ABBREVIATIONS, "regionsFixed": geocoder.REGIONS, "fixedPlaces": geocoder.FIXED_PLACES,
        "historical": {k: [*v[:3], sorted(v[3])] for k, v in geocoder.HISTORICAL.items()},
        "labels1987": geocoder._LABELS_1987, "eastGermany": sorted(geocoder._EAST_GERMANY),
        "countries": {iso: {**row(gazetteer.places[id_]), "label": label} for iso, (id_, label) in gazetteer.countries.items()},
        "regions": {code: row(gazetteer.places[id_]) for code, id_ in gazetteer.regions.items()},
        "aliasPlaces": {i: row(gazetteer.places[i]) for i in geocoder.ALIASES.values() if isinstance(i, int)},
    })
    print(f"places: {len(shards)} files, {sum((OUT / 'places' / f'{n}.json').stat().st_size for n in shards) / 1e6:.1f} MB")


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    with Elasticsearch("http://127.0.0.1:9200", request_timeout=120) as client:
        docs = [hit["_source"] for hit in helpers.scan(client, index=INDEX, size=500)]
        assert len(docs) == 21578, len(docs)
        docs.sort(key=lambda d: int(d["id"]))
        build_documents(docs)
        build_terms(client, docs)
    build_vectors(docs)
    build_places()


if __name__ == "__main__":
    main()
