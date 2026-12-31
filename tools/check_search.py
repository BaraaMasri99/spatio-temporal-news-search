"""Compare the browser demo with the real search (Elasticsearch) on the same queries.

    python check_search.py expected FILE        (project environment, index running)
    python check_search.py compare FILE URL     (environment with playwright)
"""
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def queries():
    listed = json.loads((ROOT / "evaluation/queries.json").read_text())
    listed += json.loads((ROOT / "evaluation/training_queries.json").read_text())
    rows = [[q["text"], q["time"], q["place"]] for q in listed]
    texts = ["Reagan's trade policy", "U.S. dollar", "OPEC", "the", "money supply M-1", "stock split", "zzzzqqq", "acquisition of shares",
             "Iran oil tanker attack", "unemployment falls", "coffee quotas ICO", "bank's prime rate 7-3/4", "earthquake", "gold mine Brazil", "tariffs on Japanese semiconductors"]
    times = ["", "March 1987", "last week", "19 October 1987", "summer 1987", "nonsense", "1986"]
    places = ["", "Japan", "Texas", "Paris, Texas", "Soviet Union", "Nowhereland", "Kuwait", "Europe", "New York"]
    random.seed(2)
    return rows + [[t, random.choice(times), random.choice(places)] for t in texts] + [["", t, p] for t, p in zip(times, places)]


def expected(path):
    from elasticsearch import Elasticsearch
    from src.analytics._filters import UnresolvedFilters
    from src.analytics.georeferences import top_georeferences_with_warnings
    from src.analytics.timeline import daily_counts_with_warnings
    from src.retrieval.autocomplete import autocomplete
    from src.retrieval.query_analyzer import analyze_query
    from src.retrieval.query_builder import active_signals
    from src.retrieval.ranking import search
    client = Elasticsearch("http://127.0.0.1:9200", request_timeout=60)

    def run(row):
        raw = dict(zip(("text", "time", "place"), row))
        usable = active_signals(analyze_query(raw), "D")
        out = {"raw": raw, "search": {v: search(raw, v, 100, client=client) for v in "ABCD"} if usable else None}
        for name, service in (("georeferences", top_georeferences_with_warnings), ("timeline", daily_counts_with_warnings)):
            try:
                out[name] = service(raw)
            except UnresolvedFilters as error:
                out[name] = {"error": error.warnings}
        return out

    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(run, queries()))
        words = ["coc", "cocao", "bahia", "oil pri", "japan", "u.s.", "reagen", "intrest", "gold", "bank of", "opec m", "dolar", "xqzv", "sugar q", "tra", "petrolium", "the"]
        titles = dict(zip(words, pool.map(autocomplete, words)))
        titles_seen = client.search(index="reuters21578", query={"match_all": {}}, size=10000, source_includes=["title"])["hits"]["hits"]
    analyzed = {}
    for hit in random.sample(titles_seen, 300):
        text = hit["_source"]["title"]
        analyzed[text] = [[t["token"] for t in client.indices.analyze(index="reuters21578", field=f, text=text)["tokens"]] for f in ("title", "content")]
    Path(path).write_text(json.dumps({"answers": answers, "autocomplete": titles, "analyzed": analyzed}))
    print(len(answers), "queries")


def compare(path, url):
    from playwright.sync_api import sync_playwright
    want = json.loads(Path(path).read_text())
    with sync_playwright() as p:
        page = p.chromium.launch().new_page()
        page.on("pageerror", lambda e: print("PAGE ERROR", e))
        page.goto(url)
        page.wait_for_selector("#demo-status[data-state=ready], #demo-status[data-state=error]", timeout=60000)
        print("status:", page.inner_text("#demo-status"))
        got = page.evaluate("""async ([want, url]) => {
          const { titleTerms, contentTerms } = await import(url + "engine/text.js");
          const post = async (path, body) => { const r = await fetch(path, { method: "POST", body: JSON.stringify(body) }); return [r.status, await r.json()]; };
          const out = { answers: [], autocomplete: {}, analyzed: {} };
          for (const { raw } of want.answers) {
            const row = { search: {} };
            for (const variant of "ABCD") row.search[variant] = await post("/search", { ...raw, variant, limit: 100 });
            row.georeferences = await post("/georeferences", raw);
            row.timeline = await post("/timeline", raw);
            out.answers.push(row);
          }
          for (const q of Object.keys(want.autocomplete)) out.autocomplete[q] = (await (await fetch("/autocomplete?q=" + encodeURIComponent(q))).json()).suggestions;
          for (const t of Object.keys(want.analyzed)) out.analyzed[t] = [titleTerms(t), contentTerms(t)];
          return out;
        }""", [want, url])
    for variant in "ABCD":
        top1 = top10 = n = 0
        overlap = worst = total = 0.0
        notes = []
        for w, g in zip(want["answers"], got["answers"]):
            code, answer = g["search"][variant]
            if w["search"] is None:
                assert code == 422, (w["raw"], code)
                continue
            real = w["search"][variant]
            if real["warnings"] != answer["warnings"]:
                notes.append(("warnings", w["raw"], real["warnings"], answer["warnings"]))
            a, b = [r["id"] for r in real["results"]], [r["id"] for r in answer["results"]]
            if not a or not b:
                if a != b:
                    notes.append(("empty", w["raw"], len(a), len(b)))
                continue
            n += 1
            top1 += a[0] == b[0]
            top10 += a[:10] == b[:10]
            overlap += len(set(a[:10]) & set(b[:10])) / len(set(a[:10]))
            scores = {r["id"]: r["score"] for r in answer["results"]}
            worst = max([worst] + [abs(r["score"] - scores[r["id"]]) for r in real["results"][:10] if r["id"] in scores])
            total += abs(real["total"] - answer["total"])
        print(f"{variant}: {n} queries, same first result {top1}, same top 10 in order {top10}, top-10 overlap {overlap / n:.3f}, "
              f"largest score difference {worst:.4f}, mean candidate-count difference {total / n:.1f}")
        for note in notes[:5]:
            print("  ", note)
    for name in ("georeferences", "timeline"):
        bad = []
        for w, g in zip(want["answers"], got["answers"]):
            code, answer = g[name]
            real = w[name]
            if "error" in real:
                same = code == 422 and answer["warnings"] == real["error"]
            elif name == "timeline":
                same = real == answer
            else:
                key = lambda r: [(p["name"], p["count"]) for p in r["places"]]
                close = lambda p, q: all(abs(p["location"][k] - q["location"][k]) < 0.0001 for k in ("lat", "lon"))
                same = (real["warnings"] == answer["warnings"] and key(real) == key(answer)
                        and all(map(close, real["places"], answer["places"])))
            if not same:
                bad.append((w["raw"], str(real)[:300], str(answer)[:300]))
        print(f"{name}: {len(bad)} of {len(want['answers'])} different")
        for item in bad[:3]:
            print("  ", item)
    bad = [(q, a, got["autocomplete"][q]) for q, a in want["autocomplete"].items() if a != got["autocomplete"][q]]
    print(f"autocomplete: {len(bad)} of {len(want['autocomplete'])} different")
    for item in bad[:6]:
        print("  ", item)
    bad = [(t, a, got["analyzed"][t]) for t, a in want["analyzed"].items() if a != got["analyzed"][t]]
    print(f"word analysis: {len(bad)} of {len(want['analyzed'])} different")
    for item in bad[:6]:
        print("  ", item)


if __name__ == "__main__":
    {"expected": expected, "compare": compare}[sys.argv[1]](*sys.argv[2:])
