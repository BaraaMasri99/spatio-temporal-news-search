"""Choose one representative location without changing extraction predictions."""

from collections import Counter

from src.extraction import geocoder
from src.extraction.geographical import extract_places, geocode_dateline, georeference


def _point(location: dict | None) -> dict | None:
    """
    Validate a candidate coordinate dictionary and return only lat/lon, or None for
    missing or invalid coordinates.
    """
    if not isinstance(location, dict):
        return None
    lat, lon = location.get("lat"), location.get("lon")
    if type(lat) not in (int, float) or type(lon) not in (int, float):
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return {"lat": lat, "lon": lon}
    return None


def _country_point(label: str) -> dict | None:
    """Restrict lookup to GeoNames country rows, never cities or region aliases."""
    key = geocoder.normalize_name(label)
    target = geocoder.ALIASES.get(key, key)
    if not key or target in geocoder.HISTORICAL:
        return None

    # The public geocoder omits feature type. Reuse its cached country index.
    gazetteer = geocoder._load()
    iso = {"zaire": "CD", "burma": "MM"}.get(key, target)
    if iso not in gazetteer.countries:
        iso = next((code for code, (_, name) in gazetteer.countries.items()
                    if geocoder.normalize_name(name) == key), None)
    if iso is None:
        return None
    country_id, _ = gazetteer.countries[iso]
    country = gazetteer.places[country_id]
    return _point({"lat": country.lat, "lon": country.lon})


def _body_mentions(article: dict, names: list[str]) -> list[dict]:
    """
    Extract and resolve body mentions for the second geopoint fallback. Title names can
    provide context without receiving votes in the body frequency count.
    """
    content = article.get("content") or ""
    if not content.strip():
        return []
    body = extract_places(content)
    if not body:
        return []

    # Keep title names as disambiguation hints without adding votes for them.
    body_names = set(body)
    hints = sorted(set(names) - body_names)
    context = {"title": article.get("title") or "", "content": content,
               "dateline": article.get("dateline") or ""}
    resolved = georeference(context, body + hints)
    return [ref for ref in resolved if ref["text"] in body_names]


def select_geopoint(article: dict) -> tuple[dict | None, str | None]:
    """Prefer the dateline, then the most mentioned point, then the first PLACES label."""
    mentions = article.get("georeferences") or []
    names = [ref["text"] for ref in mentions if ref.get("text")]
    dateline = article.get("dateline")
    if dateline:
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
        (lat, lon), _ = counts.most_common(1)[0]
        return {"lat": lat, "lon": lon}, "body"

    places = article.get("places")
    if places and places[0]:
        point = _country_point(places[0])
        if point is not None:
            return point, "places_centroid"
    return None, None
