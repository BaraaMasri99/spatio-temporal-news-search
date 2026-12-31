"""Compare the JavaScript date and place rules with the project's Python rules.

Needs playwright with chromium, a local web server for the demo folder (URL as argument) and the index.
Writes the expected answers with `python check_ports.py expected FILE`, compares with `compare FILE URL`.
"""
import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def expected(path):
    from elasticsearch import Elasticsearch, helpers
    from src.extraction import geocoder
    from src.extraction.temporal import normalize_query_time
    from src.analytics._filters import _place_metadata
    geocoder._cache()
    geocoder.LOOKUP_CACHE = Path(tempfile.mkdtemp()) / "cache.jsonl"  # leave the project's cache alone
    random.seed(1)
    times, places = set(), set()
    with Elasticsearch("http://127.0.0.1:9200") as client:
        for hit in helpers.scan(client, index="reuters21578", _source=["temporal_expressions.text", "georeferences.text", "title"]):
            source = hit["_source"]
            times |= {t["text"] for t in source.get("temporal_expressions", [])}
            places |= {g["text"] for g in source.get("georeferences", [])}
            if random.random() < 0.1:
                times.add(source["title"])
    times = sorted(times)
    parts = random.sample(times, min(1500, len(times)))
    times = random.sample(times, min(9000, len(times))) + [f"{a} {j} {b}" for a, b, j in zip(parts, reversed(parts), ["to", "and", "-"] * 500)]
    for edge in ["early", "mid", "late", "end of", "beginning of", "first week of", "last week of", "first half of", "week ended", "second quarter of", "year ending"]:
        times += [f"{edge} {x}" for x in ["March", "March 1987", "1986", "June 15", "last year", "the 1980s", "third quarter", "summer 1987"]]
    times += ["February 31", "1987 February", "1987-03", "1987-02-30", "may", "weekend", "next Friday", "soon", "", "15 June 1987", "12-15 March", "30 Feb 1987", "two decades ago"]
    refs = [None, "1987-02-26", "1987-12-31", "1987-03-31"]
    time_cases = [[t, r] for i, t in enumerate(times) for r in (None, refs[i % 4])]
    gazetteer = geocoder._load()
    names = [p.name for p in random.sample(list(gazetteer.places.values()), 4000)]
    base = sorted(places) + names + list(geocoder.ALIASES) + list(geocoder.REGIONS) + list(geocoder.GENERIC) + list(geocoder.HISTORICAL)
    qualifiers = ["Texas", "France", "Calif.", "N.Y.", "Ontario", "west germany", "Brazil", "England", "USSR", "ILL", "Nowhere", "United States"]
    cases = base + [n.upper() for n in base[::7]] + [f"{n}, {random.choice(qualifiers)}" for n in random.sample(base, 4000)]
    cases += ["Paris, Texas", "Paris, France", "New York, N.Y.", "London, Ontario", "  the   Persian Gulf ", "U.S.", "US", "Calif.", ", Texas", "Tokyo,", "São Paulo", "123", "Cairo, Ill."]
    place_cases = []
    for name in cases:
        point = geocoder.geocode_query_place(name)
        clean = " ".join(name.split())
        mode = _place_metadata(clean, point) if point else None
        place_cases.append([name, point, mode])
    Path(path).write_text(json.dumps({"times": [[t, r, normalize_query_time(t, r)] for t, r in time_cases], "places": place_cases}))
    print(len(time_cases), "times,", len(place_cases), "places")


def compare(path, url):
    from playwright.sync_api import sync_playwright
    cases = json.loads(Path(path).read_text())
    with sync_playwright() as p:
        page = p.chromium.launch().new_page()
        page.goto(url + "demo.css")
        wrong = page.evaluate("""async ([cases, url]) => {
          const { normalizeQueryTime } = await import(url + "engine/time.js"), { Places } = await import(url + "engine/places.js");
          const json = async (path) => (await fetch(url + "data/" + path)).json();
          const places = new Places(await json("places/core.json"), json), wrong = [];
          const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
          for (const [text, ref, want] of cases.times) {
            const got = normalizeQueryTime(text, ref);
            if (!same(got && [got.start, got.end], want && [want.start, want.end])) wrong.push(["time", text, ref, want, got]);
          }
          for (const [name, want, mode] of cases.places) {
            const got = await places.geocodeQuery(name);
            const flat = (p) => p && [p.lat, p.lon, p.country];
            if (!same(flat(got), flat(want))) wrong.push(["place", name, want, got]);
            else if (got) {
              const m = await places.filterMode(name.trim().split(/\\s+/).join(" "), got);
              if (!same(m, mode)) wrong.push(["mode", name, mode, m]);
            }
          }
          return wrong;
        }""", [cases, url])
    print(len(cases["times"]), "times,", len(cases["places"]), "places,", len(wrong), "different")
    for item in wrong[:25]:
        print(json.dumps(item, ensure_ascii=False))


if __name__ == "__main__":
    {"expected": expected, "compare": compare}[sys.argv[1]](*sys.argv[2:])
