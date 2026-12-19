"""Extract place names with spaCy and turn them into georeferences (SCRUMIR-10).

Candidates are the GPE, LOC and FAC entities of en_core_web_lg. Headlines are
passed as they are: on a sample of 2,500, title-casing them first found fewer
places (418 against 571). Names the gazetteer cannot resolve are dropped.

Usage from the repository root, after building the gazetteer (see geocoder.py):

    python -m src.extraction.geographical

reads data/processed/articles.jsonl and writes georeferences.jsonl and
georeferences_report.json, with the most common unresolved names, next to it.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import Iterable, Iterator, Optional

from src.extraction.geocoder import geocode_place

MODEL_NAME = "en_core_web_lg"
PLACE_LABELS = {"GPE", "LOC", "FAC"}
PROCESSED_DIR = Path("data/processed")

# "NEW YORK, March 2" or "ST. LOUIS, MO., Feb 26": the part before the date.
_DATELINE_DATE = re.compile(r"[\s,-]*\b(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*\.?\s*\d.*\Z",
                            re.I | re.S)


@lru_cache(maxsize=1)
def _load_model():
    """
    Load the pinned spaCy NER pipeline once on demand; exclude components unnecessary
    for extracting place entities.
    """
    import spacy  # here, so that importing this module loads nothing

    # NER does not need the other components; leaving them out is much faster.
    return spacy.load(MODEL_NAME, exclude=["tagger", "parser", "attribute_ruler", "lemmatizer"])


def _clean(name: str) -> str:
    """Remove "the" and "'s" and undo headline capitals: "BAHIA" -> "Bahia"."""
    name = " ".join(name.split())
    name = re.sub(r"^the\s+", "", name, flags=re.I)
    name = re.sub(r"['\u2019\"]s?$", "", name).strip(" ,;:-\"'()<>")
    if name.isupper() and "." not in name and len(name) > 3 and name != "USSR":
        name = name.title()
    return name


def _places(doc) -> list[str]:
    """
    Collect cleaned GPE, LOC and FAC names from one spaCy document in mention order,
    including repeats and the U.S. Gulf distinction.
    """
    names = []
    for entity in doc.ents:
        if entity.label_ not in PLACE_LABELS:
            continue
        name = _clean(entity.text)
        if name == "Gulf" and re.search(r"U\.?S\.?\s+(?:the\s+)?\Z", doc.text[:entity.start_char]):
            name = "U.S. Gulf"  # not the Persian Gulf
        # Lowercase scraps such as "fl" are currencies and units.
        if name and not (name.islower() and len(name) <= 3):
            names.append(name)
    return names


def extract_places_batch(texts: Iterable[str], batch_size: int = 64) -> Iterator[list[str]]:
    """Yield the place names of each text; much faster than one call per text."""
    for doc in _load_model().pipe(texts, batch_size=batch_size):
        yield _places(doc)


def extract_places(text: str) -> list[str]:
    """Return candidate place names in text order, repeated mentions included."""
    return next(extract_places_batch([text]))


def dateline_city(dateline: str) -> str:
    """'SALVADOR, Feb 26' -> 'Salvador'. Keeps a state: 'Detroit, Mich.'."""
    city = _DATELINE_DATE.sub("", dateline).split("/")[0].strip(" ,-")
    return ", ".join(part.title() if part.isupper() and "." not in part else part for part in city.split(", "))


def geocode_dateline(article: dict, places: Iterable[str] = ()) -> Optional[dict]:
    """Geocode an article's dateline, the first choice for its geopoint.

    `places` are the names found in the article; they settle ambiguous cities.
    """
    city = dateline_city(article["dateline"])
    if not city:
        return None
    return geocode_place(city.split(",")[0], {"places": list(places), "text": city, "allow_small": True})


def georeference(article: dict, places: list[str]) -> list[dict]:
    """Geocode the names found in an article. Unresolved names are omitted."""
    text = f"{article['title']}\n{article['content']}"
    context = {"dateline": dateline_city(article["dateline"]).split(",")[0], "places": sorted(set(places)), "text": text}
    # Resolve each distinct name in its article context, then restore repeated mentions in original order.
    resolved = {name: geocode_place(name, context) for name in context["places"]}
    return [{"text": name, "location": {"lat": resolved[name]["lat"], "lon": resolved[name]["lon"]},
             "country": resolved[name]["country"]} for name in places if resolved[name]]


def extract_georeferences(articles: Iterable[dict], batch_size: int = 64) -> Iterator[list[dict]]:
    """Yield the `georeferences` of each parsed article, in order.

    Only title, body and dateline are used, never `places`. The dateline gives
    context but is not a georeference itself; see geocode_dateline.
    """
    for article, places in _with_places(articles, batch_size):
        yield georeference(article, places)


def _with_places(articles: Iterable[dict], batch_size: int) -> Iterator[tuple[dict, list[str]]]:
    """
    Yield each article with its candidate names, using bounded batches to keep memory
    and article alignment manageable.
    """
    articles = iter(articles)
    while batch := list(islice(articles, batch_size)):
        texts = (f"{a['title']}\n{a['content']}" for a in batch)
        yield from zip(batch, extract_places_batch(texts, batch_size))


def main(directory: Path = PROCESSED_DIR) -> dict:
    """Process the whole collection, then write and print a report."""
    counts, resolved, unresolved = Counter(), Counter(), Counter()
    with open(directory / "articles.jsonl", encoding="utf-8") as source, \
            open(directory / "georeferences.jsonl", "w", encoding="utf-8") as out:
        for article, places in _with_places((json.loads(line) for line in source), 64):
            found = georeference(article, places)
            names = {g["text"] for g in found}
            counts["articles"] += 1
            counts["articles_with_georeferences"] += bool(found)
            counts["mentions"] += len(places)
            counts["resolved_mentions"] += len(found)
            counts["with_dateline"] += bool(article["dateline"])
            dateline = geocode_dateline(article, places)
            counts["resolved_datelines"] += bool(dateline)
            if article["dateline"] and not dateline:
                unresolved["dateline: " + dateline_city(article["dateline"])] += 1
            resolved.update(names)
            unresolved.update(set(places) - names)
            out.write(json.dumps({"id": article["id"], "georeferences": found, "dateline": dateline}) + "\n")
    report = {**counts, "distinct_resolved": len(resolved), "distinct_unresolved": len(unresolved),
              "top_unresolved": unresolved.most_common(100)}
    (directory / "georeferences_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "top_unresolved"}, indent=2))
    return report


if __name__ == "__main__":
    main()
