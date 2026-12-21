"""Find places using spaCy and turn their names into coordinates (SCRUMIR-10).

Use the GPE, LOC and FAC labels from en_core_web_lg.
Keep original headline case because it found more places in our sample
(571 rather than 418). Drop names that GeoNames cannot resolve.

After building GeoNames, run:
    python -m src.extraction.geographical

Read data/processed/articles.jsonl and write georeferences.jsonl
and georeferences_report.json.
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
# Set of spaCy entity labels for countries/cities, locations and facilities.
PLACE_LABELS = {"GPE", "LOC", "FAC"}
PROCESSED_DIR = Path("data/processed")

# "NEW YORK, March 2" or "ST. LOUIS, MO., Feb 26": the part before the date.
_DATELINE_DATE = re.compile(r"[\s,-]*\b(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*\.?\s*\d.*\Z",
                            re.I | re.S)


@lru_cache(maxsize=1)
def _load_model():
    """Load the spaCy model once, keeping only the parts needed for NER."""
    import spacy  # here, so that importing this module loads nothing

    # NER does not need the other components; leaving them out is much faster.
    return spacy.load(MODEL_NAME, exclude=["tagger", "parser", "attribute_ruler", "lemmatizer"])


def _clean(name: str) -> str:
    """Remove "the" and "'s" and undo headline capitals: "BAHIA" -> "Bahia"."""
    name = " ".join(name.split())
    # Remove a leading "the" and trailing possessive letters or punctuation.
    name = re.sub(r"^the\s+", "", name, flags=re.I)
    name = re.sub(r"['\u2019\"]s?$", "", name).strip(" ,;:-\"'()<>")
    if name.isupper() and "." not in name and len(name) > 3 and name != "USSR":
        name = name.title()
    return name


def _places(doc) -> list[str]:
    """Collect place names from spaCy, keeping repeated mentions."""
    names = []
    # Loop through the named entities found by spaCy.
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
    """Find place names for several texts at a time."""
    # Process several texts together to make NER faster.
    for doc in _load_model().pipe(texts, batch_size=batch_size):
        yield _places(doc)


def extract_places(text: str) -> list[str]:
    """Find the place names in one text, including repeats."""
    return next(extract_places_batch([text]))


def dateline_city(dateline: str) -> str:
    """'SALVADOR, Feb 26' -> 'Salvador'. Keeps a state: 'Detroit, Mich.'."""
    # Remove the date and keep the city part before any slash.
    city = _DATELINE_DATE.sub("", dateline).split("/")[0].strip(" ,-")
    # Convert uppercase city names to normal case while keeping abbreviations.
    return ", ".join(part.title() if part.isupper() and "." not in part else part for part in city.split(", "))


def geocode_dateline(article: dict, places: Iterable[str] = ()) -> Optional[dict]:
    """Find the dateline city using other places in the article as hints."""
    city = dateline_city(article["dateline"])
    if not city:
        return None
    return geocode_place(city.split(",")[0], {"places": list(places), "text": city, "allow_small": True})


def georeference(article: dict, places: list[str]) -> list[dict]:
    """Find coordinates for extracted names. Skip unknown places."""
    text = f"{article['title']}\n{article['content']}"
    # Use the dateline and extracted names as context for ambiguous places.
    context = {"dateline": dateline_city(article["dateline"]).split(",")[0], "places": sorted(set(places)), "text": text}
    # Resolve each distinct name in its article context, then restore repeated mentions in original order.
    resolved = {name: geocode_place(name, context) for name in context["places"]}
    # Build the georeference list for every successfully resolved mention.
    return [{"text": name, "location": {"lat": resolved[name]["lat"], "lon": resolved[name]["lon"]},
             "country": resolved[name]["country"]} for name in places if resolved[name]]


def extract_georeferences(articles: Iterable[dict], batch_size: int = 64) -> Iterator[list[dict]]:
    """Find georeferences for each article using its title, body and dateline.
    Use the dateline for context. Do not use Reuters PLACES labels.
    """
    for article, places in _with_places(articles, batch_size):
        yield georeference(article, places)


def _with_places(articles: Iterable[dict], batch_size: int) -> Iterator[tuple[dict, list[str]]]:
    """Read articles in small batches and return each with its place names."""
    articles = iter(articles)
    # Take the next batch from the iterator until no articles remain.
    while batch := list(islice(articles, batch_size)):
        texts = (f"{a['title']}\n{a['content']}" for a in batch)
        # Pair each article with its own extracted place names.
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
            # Count names that the geocoder failed to resolve.
            unresolved.update(set(places) - names)
            out.write(json.dumps({"id": article["id"], "georeferences": found, "dateline": dateline}) + "\n")
    report = {**counts, "distinct_resolved": len(resolved), "distinct_unresolved": len(unresolved),
              "top_unresolved": unresolved.most_common(100)}
    (directory / "georeferences_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "top_unresolved"}, indent=2))
    return report


if __name__ == "__main__":
    main()
