"""Find coordinates for place names using offline GeoNames (SCRUMIR-10).

Build the gazetteer once:
    python -m src.extraction.geocoder

1. Clean the name and check known aliases, such as U.S. and West Germany.
2. Score matching places using population and place type. Alternate names get lower scores.
3. Use other names in the article to help choose the place. A qualifier like Paris, Texas gets a large bonus.
   A clear state abbreviation must match that state.
4. Small towns (under 50,000 people) normally need extra evidence.

Salvador usually means the city in Brazil. Georgia usually means the U.S.
state unless the context points to the Soviet republic.
Use country names from 1987, such as Soviet Union and West Germany.

Do not use Reuters PLACES labels. Save lookup decisions by name and context
in data/cache/geocode_cache.jsonl.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import unicodedata
import urllib.request
import zipfile
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, Optional

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "cache"
SOURCE_DIR = CACHE_DIR / "geonames"
GAZETTEER = CACHE_DIR / "gazetteer.tsv"
GAZETTEER_INFO = CACHE_DIR / "gazetteer_info.json"
LOOKUP_CACHE = CACHE_DIR / "geocode_cache.jsonl"
GEONAMES_URL = "https://download.geonames.org/export/dump/"
RULES_VERSION = 1  # raise it when a rule or alias changes, so old decisions are dropped

SMALL_TOWN = 50_000
AMBIGUOUS_MARGIN = 0.5

# Countries in GeoNames that were not independent states in 1987.
NEW_STATES = set("AM AZ BA BY CZ EE ER GE HR KG KZ LT LV MD ME MK NA PS RS RU SI SK SS TJ TL TM UA UZ XK".split())
SOVIET = set("AM AZ BY EE GE KG KZ LT LV MD RU TJ TM UA UZ".split())

# States that no longer exist: (lat, lon, country label, ISO codes it supports as context).
HISTORICAL = {
    "soviet union": (60.0, 90.0, "soviet union", SOVIET),
    "west germany": (50.5, 8.5, "west germany", {"DE"}),
    "east germany": (52.4, 12.9, "east germany", {"DE"}),
    "yugoslavia": (44.0, 18.5, "yugoslavia", {"RS", "HR", "SI", "BA", "MK", "ME"}),
    "czechoslovakia": (49.4, 17.2, "czechoslovakia", {"CZ", "SK"}),
}
# Map modern country codes to their corresponding 1987 states.
_LABELS_1987 = {code: state for state in ("soviet union", "yugoslavia", "czechoslovakia")
                for code in HISTORICAL[state][3]}
_LABELS_1987.update({"CD": "zaire", "MM": "burma"})
_EAST_GERMANY = {"DE.11", "DE.12", "DE.13", "DE.14", "DE.15"}  # today's eastern states, without Berlin

# Alias -> historical state, ISO country, "ISO.admin1" region, or GeoNames id.
ALIASES: dict[str, object] = {
    "ussr": "soviet union", "soviet": "soviet union", "russia": "soviet union",
    "federal republic of germany": "west germany", "german democratic republic": "east germany",
    "germany": "west germany",
    "us": "US", "usa": "US", "united states": "US", "united states of america": "US", "america": "US",
    "uk": "GB", "britain": "GB", "great britain": "GB", "united kingdom": "GB",
    "korea": "KR", "south korea": "KR", "s korea": "KR", "north korea": "KP", "n korea": "KP",
    "nz": "NZ", "s africa": "ZA", "north yemen": "YE", "south yemen": "YE", "ny": "US.NY", "bc": "CA.02", "holland": "NL", "ireland": "IE", "uae": "AE",
    "china": "CN", "mainland china": "CN", "congo": "CG",
    "new york": 5128581, "washington": 4140963, "washington dc": 4140963, "dc": 4140963,
    "washington state": "US.WA", "new york state": "US.NY", "west texas": "US.TX", "southern california": "US.CA",
    "united nations": 5128581,
    # The city, not the province of the same name.
    "buenos aires": 3435910, "rio de janeiro": 3451190, "rio": 3451190, "sao paulo": 3448439,
    "hormuz": 287878, "mideast": 6269133, "atlantic": 3373405, "north atlantic": 3373405, "pacific": 2363254,
    "mediterranean": 363196, "aegean": 265695,
}

# Associated Press style abbreviations, used after US town names.
STATE_ABBREVIATIONS = {
    "ala": "AL", "ariz": "AZ", "ark": "AR", "calif": "CA", "colo": "CO", "conn": "CT", "del": "DE", "fla": "FL",
    "ga": "GA", "ill": "IL", "ind": "IN", "kan": "KS", "kans": "KS", "ky": "KY", "la": "LA", "md": "MD",
    "mass": "MA", "mich": "MI", "minn": "MN", "miss": "MS", "mo": "MO", "mont": "MT", "neb": "NE", "nev": "NV",
    "nh": "NH", "nj": "NJ", "nm": "NM", "ny": "NY", "nc": "NC", "nd": "ND", "okla": "OK", "ore": "OR", "pa": "PA",
    "ri": "RI", "sc": "SC", "sd": "SD", "tenn": "TN", "tex": "TX", "va": "VA", "vt": "VT", "wash": "WA",
    "wva": "WV", "wis": "WI", "wisc": "WI", "wyo": "WY",
}
# GeoNames has two Persian Gulf entries, one of them labelled Iran, so the neutral
# one is fixed here with the Reuters short form "the Gulf" (Q2 depends on it).
# "U.S. Gulf" means the grain and oil ports on the Gulf of Mexico.
# The others are approximate centres that GeoNames lacks or puts in odd places.
REGIONS = {
    "persian gulf": (27.0, 51.0), "arabian gulf": (27.0, 51.0), "gulf": (27.0, 51.0),
    "us gulf": (28.5, -91.0), "gulf coast": (28.5, -91.0), "us gulf coast": (28.5, -91.0),
    "mideast gulf": (27.0, 51.0), "latin america": (-10.0, -65.0), "central america": (13.0, -85.0),
    "far east": (30.0, 115.0), "southeast asia": (10.0, 106.0), "south east asia": (10.0, 106.0),
    "scandinavia": (63.0, 15.0), "new england": (43.9, -71.5),
}
# Single places that need a 1987 label or that no longer pass the population rule.
FIXED_PLACES = {
    "west berlin": (52.5, 13.28, "west germany"), "east berlin": (52.52, 13.45, "east germany"),
    "chernobyl": (51.27, 30.22, "soviet union"), "netherlands antilles": (12.2, -68.97, "netherlands antilles"),
}
# Words that NER tags as places but that name no single place.
GENERIC = {
    "north", "south", "east", "west", "northeast", "northwest", "southeast", "southwest", "northern", "southern",
    "eastern", "western", "central", "midwest", "east coast", "west coast", "coast", "delta", "base", "capital",
    "trail", "dome", "island", "islands", "third world", "wall street", "white house", "capitol hill", "kingdom",
    "ministry", "southern district", "northern district", "eastern district", "western district",
}


class Place(NamedTuple):
    """Store a place's name, coordinates, type, country, region, population and score."""
    id: int
    name: str
    lat: float
    lon: float
    kind: str  # country, region, city, area
    country: str  # ISO code or ""
    admin: str  # "US.TX" or ""
    population: int
    score: float


class Gazetteer(NamedTuple):
    """Keep dictionaries of places, names, countries and regions in memory."""
    places: dict[int, Place]
    names: dict[str, list[tuple[int, bool]]]  # key -> (id, is a main name)
    countries: dict[str, tuple[int, str]]  # ISO -> (id, label)
    regions: dict[str, int]  # "US.TX" -> id


def normalize_name(name: str) -> str:
    """'the U.S.' -> 'us', "Côte d'Ivoire's" -> 'cote d ivoire'."""
    name = unicodedata.normalize("NFKD", name.replace("\u2019", "'"))
    # Remove accent marks and convert the name to lowercase.
    name = "".join(ch for ch in name if not unicodedata.combining(ch)).casefold().strip()
    name = re.sub(r"'s?$", "", name)
    # Remove dots and replace other punctuation with spaces.
    name = re.sub(r"[^\w]+", " ", name.replace(".", "")).strip()
    return re.sub(r"^the ", "", name)


# --- gazetteer build --------------------------------------------------------

_AREA_SCORES = {"CONT": 9.0, "OCN": 9.0, "SEA": 8.0, "GULF": 7.5, "STRT": 7.0, "CHN": 6.0, "CNL": 6.0, "RGN": 6.0,
                "ISLS": 5.5, "ISL": 5.5, "PEN": 5.5, "BAY": 5.0, "LK": 5.0, "LKS": 5.0, "MTS": 5.0, "STM": 5.0}


def _keep(feature_class: str, code: str, population: int, alternates: int) -> bool:
    """Choose which GeoNames rows to save in the smaller offline file."""
    # Keep countries and first-level regions such as states.
    if feature_class == "A":
        return code == "ADM1" or (code.startswith("PCL") and code != "PCLH")
    # Keep populated towns and cities, including capitals.
    if feature_class == "P":
        return code not in ("PPLH", "PPLQ", "PPLW") and (population >= 1000 or code in ("PPLC", "PPLA"))
    return feature_class in "HLT" and code in _AREA_SCORES and alternates >= 5


def _download(name: str) -> Path:
    """Reuse an existing GeoNames file or download it if needed."""
    path = SOURCE_DIR / name
    if not path.exists():
        print(f"downloading {GEONAMES_URL}{name}")
        SOURCE_DIR.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        urllib.request.urlretrieve(GEONAMES_URL + name, part)
        part.replace(path)
    return path


def _sha256(path: Path) -> str:
    """Calculate a file hash to identify the exact GeoNames data."""
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        # Read the file in 1 MB chunks until the end.
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build_gazetteer() -> int:
    """Build the local GeoNames file and return the number of saved places."""
    dump, countries = _download("allCountries.zip"), _download("countryInfo.txt")
    # Create a dictionary that maps GeoNames IDs to country codes and names.
    labels = {}
    for line in countries.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            cells = line.split("\t")
            labels[cells[16]] = (cells[0], cells[4].lower().removeprefix("the "))  # geonameid -> ISO, name
    rows = 0
    with zipfile.ZipFile(dump) as archive, open(GAZETTEER, "w", encoding="utf-8", newline="\n") as out:
        snapshot = date(*archive.getinfo("allCountries.txt").date_time[:3]).isoformat()
        for line in io.TextIOWrapper(archive.open("allCountries.txt"), encoding="utf-8"):
            cells = line.rstrip("\n").split("\t")
            population, alternates = int(cells[14] or 0), cells[3].split(",") if cells[3] else []
            if not _keep(cells[6], cells[7], population, len(alternates)):
                continue
            iso, label = labels.get(cells[0], ("", ""))
            # Create a set of normalized main names, removing empty names.
            main = {normalize_name(n) for n in (cells[1], cells[2], label)} - {""}
            other = set()
            if cells[6] != "P" or population >= 15_000:  # alternates of small towns are mostly noise
                # Three-letter alternates are mostly airport codes.
                # Keep longer ASCII alternate names that are not already main names.
                other = {normalize_name(n) for n in alternates if n.isascii() and len(n) > 3} - main - {""}
            out.write("\t".join([cells[0], cells[1], cells[4], cells[5], cells[7], cells[8], cells[10], str(population),
                                 iso and label, "|".join(sorted(main)), "|".join(sorted(other))]) + "\n")
            rows += 1
    info = {"snapshot": snapshot, "rows": rows, "gazetteer_sha256": _sha256(GAZETTEER),
            "source_sha256": {p.name: _sha256(p) for p in (dump, countries)}}
    GAZETTEER_INFO.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    _load.cache_clear()
    _cache.cache_clear()
    return rows


def _score(code: str, country: str, population: int, is_country: bool) -> float:
    """Give a place a starting score based on its population and type."""
    # Use the population's logarithm so very large cities do not dominate too much.
    size = math.log10(population + 1)
    if is_country and country not in NEW_STATES:
        return 10.0
    if is_country or code == "ADM1":
        return max(size, 5.0) + 0.5
    if code in _AREA_SCORES:
        return _AREA_SCORES[code]
    # Add small score bonuses for capitals and regional seats.
    return size + {"PPLC": 1.0, "PPLA": 0.3, "PPLX": -0.3}.get(code, 0.0)


@lru_cache(maxsize=1)
def _load() -> Gazetteer:
    """Load the offline place dictionaries once and reuse them."""
    if not GAZETTEER.exists():
        raise FileNotFoundError("GeoNames extract missing; run: python -m src.extraction.geocoder")
    # Store each place by ID and keep a list of matching IDs for each name.
    places, names, countries, regions = {}, {}, {}, {}
    with open(GAZETTEER, encoding="utf-8") as source:
        for line in source:
            id_, name, lat, lon, code, iso, admin1, population, label, main, other = line.rstrip("\n").split("\t")
            id_, admin = int(id_), f"{iso}.{admin1}" if iso and admin1 not in ("", "00") else ""
            # Classify each retained GeoNames feature as a country, region, area or city.
            kind = ("country" if label else "region" if code == "ADM1" or code.startswith("PCL")
                    else "area" if code in _AREA_SCORES else "city")
            places[id_] = Place(id_, name, float(lat), float(lon), kind, iso, admin, int(population),
                                _score(code, iso, int(population), kind == "country"))
            if kind == "country":
                countries[iso] = (id_, label)
            elif code == "ADM1":
                regions[admin] = id_
            for keys, is_main in ((main, True), (other, False)):
                for key in keys.split("|") if keys else ():
                    # Add the place ID to the list for this normalized name.
                    names.setdefault(key, []).append((id_, is_main))
    return Gazetteer(places, names, countries, regions)


# --- resolution -------------------------------------------------------------

def _fixed(key: str) -> Optional[tuple[dict, set[str]]]:
    """Look up known place names and return their coordinates and region codes."""
    if key in REGIONS:
        lat, lon = REGIONS[key]
        return {"lat": lat, "lon": lon, "country": None}, set()
    if key in FIXED_PLACES:
        lat, lon, label = FIXED_PLACES[key]
        return {"lat": lat, "lon": lon, "country": label}, set()
    target = ALIASES.get(key, key if key in HISTORICAL else None)
    if target is None:
        return None
    if target in HISTORICAL:
        lat, lon, label, codes = HISTORICAL[target]
        return {"lat": lat, "lon": lon, "country": label}, set(codes)
    gazetteer = _load()
    # Convert a country or region code to its GeoNames ID.
    if isinstance(target, str):
        target = gazetteer.regions[target] if "." in target else gazetteer.countries[target][0]
    place = gazetteer.places[target]
    return _result(place), {place.country, place.admin} - {""}


def _result(place: Place) -> dict:
    """Return coordinates and the correct country name for 1987."""
    if place.country == "DE":
        label = "east germany" if place.admin in _EAST_GERMANY else "west germany"
    else:
        # Use a historical country label when available, otherwise the normal country name.
        label = _LABELS_1987.get(place.country) or _load().countries.get(place.country, (0, None))[1]
    return {"lat": place.lat, "lon": place.lon, "country": label}


def _candidates(key: str) -> list[tuple[float, Place, bool]]:
    """(score, place, whether the name is a main name) for every match."""
    found = []
    for id_, is_main in _load().names.get(key, ()):
        place = _load().places[id_]
        # The country bonus is only for a country's main name.
        score = place.score if is_main else min(place.score, max(math.log10(place.population + 1), 5.0)) - 0.5
        found.append((score, place, is_main))
    return found


def _state_abbreviation(name: str) -> Optional[str]:
    """'Calif.' or 'N.J.' -> 'US.CA'. The dot separates 'Ga.' from a word."""
    code = STATE_ABBREVIATIONS.get(normalize_name(name)) if "." in name else None
    return f"US.{code}" if code else None


@lru_cache(maxsize=50_000)
def _evidence(name: str) -> frozenset[str]:
    """Find useful country or state codes from a nearby place name."""
    state = _state_abbreviation(name)
    if state:
        return frozenset({"US", state})
    key = normalize_name(name)
    fixed = _fixed(key)
    if fixed:
        return frozenset(fixed[1])
    # Sort possible matches by their base score, highest first.
    ranked = sorted(_candidates(key), key=lambda c: -c[0])
    if not ranked or ranked[0][0] < 5 or not ranked[0][1].country:
        return frozenset()
    best = ranked[0][1]
    # Avoid using an ambiguous name as country evidence.
    if any(ranked[0][0] - score < 1 and place.country != best.country for score, place, _ in ranked[1:]):
        return frozenset()
    return frozenset({best.country, best.admin} - {""})


@lru_cache(maxsize=50_000)
def _region_code(name: str) -> Optional[str]:
    """Find the country or state code for a qualifier such as Texas."""
    key = normalize_name(name)
    if key in STATE_ABBREVIATIONS:
        return f"US.{STATE_ABBREVIATIONS[key]}"
    if isinstance(ALIASES.get(key), str) and ALIASES[key] not in HISTORICAL:
        return str(ALIASES[key])
    # Find only country and region matches for a place qualifier.
    ranked = [(score, p) for score, p, _ in _candidates(key) if p.kind in ("country", "region")]
    if not ranked:
        return None
    place = max(ranked, key=lambda c: c[0])[1]
    return place.country if place.kind == "country" else place.admin


def _qualifier(name: str, text: str) -> tuple[Optional[str], bool]:
    """Find a country or state written after a place name."""
    match = re.search(rf"\b{re.escape(name)},\s+((?:[A-Z][\w.'-]*[^\S\n]?){{1,3}})", text)
    if not match:
        return None, False
    words = match.group(1).split()
    # Try the longest qualifier first, then shorter names.
    for count in range(len(words), 0, -1):
        code = _region_code(" ".join(words[:count]))
        if code:
            return code, normalize_name(" ".join(words[:count])) in STATE_ABBREVIATIONS
    return None, False


@lru_cache(maxsize=1)
def _cache() -> dict[str, dict]:
    """Load saved geocoding decisions if the data and rules still match."""
    info = json.loads(GAZETTEER_INFO.read_text(encoding="utf-8")) if GAZETTEER_INFO.exists() else {}
    # Store the version and gazetteer checksum to detect outdated cache entries.
    header = {"rules": RULES_VERSION, "gazetteer": info.get("gazetteer_sha256")}
    if LOOKUP_CACHE.exists():
        with open(LOOKUP_CACHE, encoding="utf-8") as source:
            if source.readline().strip() == json.dumps(header):
                entries = {}
                for line in source:
                    try:
                        entry = json.loads(line)
                    except ValueError:  # a line cut off by an interrupted run
                        continue
                    entries[json.dumps([entry["name"], entry["context"]])] = entry
                return entries
    LOOKUP_CACHE.write_text(json.dumps(header) + "\n", encoding="utf-8")
    return {}


def _choose(key: str, within: Optional[str], evidence: set[str], allow_small: bool) -> tuple[Optional[dict], str]:
    """Choose the best place using the name, population and nearby evidence."""
    ranked = []
    # Start from population/type scores, then add evidence from explicit qualifiers and nearby mentions.
    for score, place, is_main in _candidates(key):
        # Check whether the candidate is in the explicitly named country or state.
        inside = (within is not None and within in (place.country, place.admin) and place.kind != "country"
                  and _load().regions.get(within) != place.id)  # "New York, N.Y." is the city
        local = is_main and place.admin in evidence
        if place.kind == "city" and place.population < SMALL_TOWN and not (inside or local or allow_small):
            # The US is mentioned almost everywhere, so it does not confirm a town.
            if place.country not in evidence or place.country == "US":
                continue
        # Give a large bonus for an explicit qualifier and a smaller bonus for nearby evidence.
        score += (20 if inside else 0) + (1 if local else 0)
        if place.country in evidence:
            score += 0.2 if place.country == "US" else 0.5
        ranked.append((score, place))
    if not ranked:
        return None, "unresolved"
    # For equal scores, choose the lowest ID. Flag close matches from different countries.
    ranked.sort(key=lambda c: (-c[0], c[1].id))
    best = ranked[0]
    ambiguous = any(best[0] - score < AMBIGUOUS_MARGIN and p.country != best[1].country for score, p in ranked[1:])
    return _result(best[1]), "ambiguous" if ambiguous else "resolved"


def geocode_place(name: str, context: Optional[dict] = None) -> Optional[dict]:
    """Return latitude, longitude and country for a place, or None if unknown.

    Context can include the dateline, other extracted places, text and allow_small.
    Use None for the country of a sea or continent.
    """
    context = context or {}
    key = normalize_name(name)
    state = _state_abbreviation(name)
    if state:
        return _result(_load().places[_load().regions[state]])
    if not key or key in GENERIC or key.isdigit():
        return None
    # Collect every gazetteer place with the same normalized name.
    candidates = [place for _, place, _ in _candidates(key)]
    is_country = any(score == 10 for score, _, _ in _candidates(key))
    within, certain = (None, False) if is_country or key in REGIONS else _qualifier(name, context.get("text", ""))
    # Create a set of country and region codes that could distinguish these places.
    relevant = {p.country for p in candidates} | {p.admin for p in candidates}
    if within not in relevant:
        if certain and candidates:  # "Encino, Calif." must not become a town in another state
            return None
        within = None  # probably a list: "London, Texas and Tokyo"
    if within is None:
        fixed = _fixed(key)
        if fixed:
            return fixed[0]
    if len(key) <= 3 and name.isupper():  # tickers and other codes
        return None
    evidence = set()
    for other in [context.get("dateline") or "", *context.get("places", ())]:
        if normalize_name(other) != key:
            # Add useful country and region codes from other mentioned places.
            evidence |= _evidence(other)
    # Only context that can change this decision goes into the cache key.
    used = {"within": within, "evidence": sorted(evidence & relevant - {""}),
            "allow_small": bool(context.get("allow_small"))}
    # Save decisions for the same data, rules, name and context.
    cache, cache_key = _cache(), json.dumps([key, used])
    if cache_key not in cache:
        # Resolve the name only if this name and context are not cached.
        result, status = _choose(key, within, set(used["evidence"]), used["allow_small"])
        cache[cache_key] = {"name": key, "context": used, "status": status, "result": result}
        with open(LOOKUP_CACHE, "a", encoding="utf-8") as out:
            out.write(json.dumps(cache[cache_key]) + "\n")
    result = cache[cache_key]["result"]
    return dict(result) if result else None


def geocode_query_place(place: str) -> Optional[dict]:
    """Find the coordinates of a query place, such as Tokyo or Paris, Texas."""
    place = " ".join(place.split())
    name, _, qualifier = place.partition(",")
    if not qualifier.strip():
        return geocode_place(name, {"allow_small": True})
    qualifier = qualifier.strip()
    qualifier = qualifier[0].upper() + qualifier[1:]  # the qualifier pattern expects a capital
    return geocode_place(name.strip(), {"allow_small": True, "text": f"{name.strip()}, {qualifier}",
                                        "places": [qualifier]})


if __name__ == "__main__":
    print(f"{build_gazetteer()} places written to {GAZETTEER}")
    print(GAZETTEER_INFO.read_text(encoding="utf-8"))
