"""Choose one location for each article using the required fallback order."""

from collections import Counter

from src.extraction import geocoder
from src.extraction.geographical import extract_places, geocode_dateline, georeference


def _point(location: dict | None) -> dict | None:
    """Check the coordinates and return lat/lon, or None if invalid."""
    if not isinstance(location, dict):
        return None
    lat, lon = location.get("lat"), location.get("lon")
    if type(lat) not in (int, float) or type(lon) not in (int, float):
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return {"lat": lat, "lon": lon}
    return None


def _country_point(label: str) -> dict | None:
    """Find the coordinates of a country in GeoNames."""
    key = geocoder.normalize_name(label)
    target = geocoder.ALIASES.get(key, key)
    if not key or target in geocoder.HISTORICAL:
        return None

    # The public geocoder omits feature type. Reuse its cached country index.
    gazetteer = geocoder._load()
    iso = {"zaire": "CD", "burma": "MM"}.get(key, target)
    # If the label is not a country code, search country names for a match.
    if iso not in gazetteer.countries:
        # Return the first matching code, or None if the country is unknown.
        iso = next((code for code, (_, name) in gazetteer.countries.items()
                    if geocoder.normalize_name(name) == key), None)
    if iso is None:
        return None
    country_id, _ = gazetteer.countries[iso]
    country = gazetteer.places[country_id]
    return _point({"lat": country.lat, "lon": country.lon})


def _body_mentions(article: dict, names: list[str]) -> list[dict]:
    """Find and resolve body places. Use title names only as hints."""
    content = article.get("content") or ""
    if not content.strip():
        return []
    body = extract_places(content)
    if not body:
        return []

    # Use title places as hints without counting them as body mentions.
    body_names = set(body)
    hints = sorted(set(names) - body_names)
    context = {"title": article.get("title") or "", "content": content,
               "dateline": article.get("dateline") or ""}
    resolved = georeference(context, body + hints)
    # Keep only resolved references that actually occur in the article body.
    return [ref for ref in resolved if ref["text"] in body_names]


def select_geopoint(article: dict) -> tuple[dict | None, str | None]:
    """Try the dateline, most mentioned body place, then first PLACES country."""
    mentions = article.get("georeferences") or []
    # Collect place names from the article's extracted references.
    names = [ref["text"] for ref in mentions if ref.get("text")]
    dateline = article.get("dateline")
    if dateline:
        # First try the city in the article's dateline.
        point = _point(geocode_dateline({"dateline": dateline}, names))
        if point is not None:
            return point, "dateline"

    # Equal coordinates combine aliases. Counter breaks ties by first occurrence.
    counts = Counter()
    for ref in _body_mentions(article, names):
        point = _point(ref.get("location"))
        if point is not None:
            counts[point["lat"], point["lon"]] += 1
    if counts:
        # Choose the coordinates with the most body mentions.
        (lat, lon), _ = counts.most_common(1)[0]
        return {"lat": lat, "lon": lon}, "body"

    # Use the first Reuters country label only as the final fallback.
    places = article.get("places")
    if places and places[0]:
        point = _country_point(places[0])
        if point is not None:
            return point, "places_centroid"
    return None, None
