"""Evaluate place and time extraction (SCRUMIR-22).

Run from the repository root:

    python -m evaluation.extraction_eval places-predict  # sample 500 articles, freeze predictions
    python -m evaluation.extraction_eval places-score    # compare the frozen predictions with PLACES
    python -m evaluation.extraction_eval time-sheet      # write the blank annotation sheet (once)
    python -m evaluation.extraction_eval time-tool       # rewrite the annotation page's article data
    python -m evaluation.extraction_eval time-score      # score the extractor on the annotations

Places: 500 articles that have Reuters PLACES labels are sampled with seed 42.
Countries are predicted from title, body and dateline with PLACES removed from
the article, and written to a file before any label is read. Scoring maps both
sides to Reuters place codes and reports micro and macro precision/recall/F1.

Time: 50 articles are sampled with seed 43, plus the handout article (NEWID 1)
as a separate required check. People annotate them blind, without the
extractor's output; the extractor only runs when scoring.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from src.parsing.reuters_parser import parse_reuters

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "reuters-21578"
OUT_DIR = ROOT / "evaluation" / "extraction"

PLACE_SEED, PLACE_SAMPLE = 42, 500
TIME_SEED, TIME_SAMPLE = 43, 50
HANDOUT_ID = "1"

# Predicted country label -> Reuters PLACES code, where hyphenating the name
# is not enough. "yemen" stays unmapped: Reuters splits it into North and
# South Yemen, and the gazetteer has one country.
TO_REUTERS = {
    "united states": "usa", "united kingdom": "uk", "soviet union": "ussr",
    "united arab emirates": "uae", "trinidad and tobago": "trinidad-tobago",
    "u.s. virgin islands": "us-virgin-islands", "republic of the congo": "congo",
    "cambodia": "kampuchea", "eswatini": "swaziland", "antigua and barbuda": "antigua",
}


def reuters_code(country: str) -> str:
    """Map a normalized country name to the Reuters editorial code used for comparison."""
    return TO_REUTERS.get(country, country.replace(" ", "-"))


def _articles() -> list[dict]:
    """Read the complete corpus from the shared Reuters parser for the offline evaluation commands."""
    return list(parse_reuters(RAW_DIR))


def _write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """Save one JSON record per line, retaining original Unicode for frozen predictions and error evidence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def _read_jsonl(path: Path) -> list[dict]:
    """Load newline-delimited saved records, ignoring blank lines."""
    with open(path, encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


# ---------------------------------------------------------------- places

def sample_place_ids(articles: list[dict], seed: int = PLACE_SEED, size: int = PLACE_SAMPLE) -> list[str]:
    """Seeded sample of articles that have PLACES labels, in NEWID order."""
    pool = sorted((a["id"] for a in articles if a["places"]), key=int)
    return sorted(random.Random(seed).sample(pool, size), key=int)


def predict_places(articles: list[dict]) -> list[dict]:
    """Countries found in each article's text and dateline. PLACES is removed first."""
    from src.extraction.geographical import extract_places_batch, geocode_dateline, georeference

    # Hold Reuters editorial labels out of extraction. They are used later as gold references in places_score.
    blind = [{**a, "places": []} for a in articles]
    texts = [f"{a['title']}\n{a['content']}" for a in blind]
    rows = []
    for article, names in zip(blind, extract_places_batch(texts)):
        found = georeference(article, names)
        dateline = geocode_dateline(article, names)
        rows.append({
            "id": article["id"],
            "dateline": article["dateline"],
            "dateline_country": dateline["country"] if dateline else None,
            "georeferences": [{"text": g["text"], "country": g["country"]} for g in found],
        })
    return rows


def predicted_countries(row: dict, use_dateline: bool = True) -> set[str]:
    """
    Convert each frozen article's extracted country labels to unique Reuters codes,
    optionally adding its separately geocoded dateline.
    """
    countries = {g["country"] for g in row["georeferences"] if g["country"]}
    if use_dateline and row["dateline_country"]:
        countries.add(row["dateline_country"])
    return {reuters_code(c) for c in countries}


def set_metrics(pairs: list[tuple[set, set]]) -> dict:
    """Micro and macro precision/recall/F1 over (gold, predicted) label sets.

    Micro counts every (article, label) pair. Macro averages per-label scores
    over every label that occurs in the gold or the predictions; a label never
    predicted has precision 0, and one never in the gold has recall 0.
    """
    tp, fp, fn = Counter(), Counter(), Counter()
    for gold, pred in pairs:
        tp.update(gold & pred)
        fp.update(pred - gold)
        fn.update(gold - pred)
    per_label, raw = {}, []
    for label in sorted(set(tp) | set(fp) | set(fn)):
        p = tp[label] / (tp[label] + fp[label]) if tp[label] + fp[label] else 0.0
        r = tp[label] / (tp[label] + fn[label]) if tp[label] + fn[label] else 0.0
        raw.append((p, r, 2 * p * r / (p + r) if p + r else 0.0))
        per_label[label] = {"tp": tp[label], "fp": fp[label], "fn": fn[label],
                            "precision": round(p, 4), "recall": round(r, 4), "f1": round(raw[-1][2], 4)}
    n = len(per_label)
    return {
        "articles": len(pairs),
        "articles_without_prediction": sum(1 for _, pred in pairs if not pred),
        "tp": sum(tp.values()), "fp": sum(fp.values()), "fn": sum(fn.values()),
        "micro": _prf(sum(tp.values()), sum(tp.values()) + sum(fp.values()), sum(tp.values()) + sum(fn.values())),
        "macro": {k: _ratio(sum(v[i] for v in raw), n) for i, k in enumerate(("precision", "recall", "f1"))},
        "labels": n,
        "per_label": per_label,
    }


def _ratio(a: float, b: float) -> float:
    """Compute a rounded ratio with zero for an empty denominator."""
    return round(a / b, 4) if b else 0.0


def _prf(hits: int, predicted: int, gold: int) -> dict:
    """Precision, recall and F1 from counts, rounded only at the end."""
    p = hits / predicted if predicted else 0.0
    r = hits / gold if gold else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)}


def places_predict(force: bool = False) -> Path:
    """
    Sample eligible article IDs with seed 42, remove labels before extraction, and save
    predictions for subsequent scoring. Protect existing predictions unless force was
    requested.
    """
    path = OUT_DIR / "place_predictions.jsonl"
    if path.exists() and not force:
        sys.exit(f"{path} exists; predictions are frozen. Use --force to predict again.")
    articles = _articles()
    ids = set(sample_place_ids(articles))
    rows = predict_places([a for a in articles if a["id"] in ids])
    _write_jsonl(path, rows)
    print(f"Wrote {len(rows)} frozen predictions to {path.relative_to(ROOT)}")
    return path


def places_score() -> dict:
    """
    Compare the unchanged seed-42 predictions with Reuters gold labels, calculate both
    text-only and text-plus-dateline metrics, and save country-level and per-article
    error evidence.
    """
    path = OUT_DIR / "place_predictions.jsonl"
    if not path.exists():
        sys.exit("Run places-predict first.")
    rows = _read_jsonl(path)
    gold = {a["id"]: set(a["places"]) for a in _articles()}
    expected = sample_place_ids([{"id": i, "places": p} for i, p in gold.items()])
    if [r["id"] for r in rows] != expected:
        sys.exit("The frozen predictions are not the seed-42 sample; run places-predict --force.")

    results, per_article = {}, []
    for name, use_dateline in (("text_and_dateline", True), ("text_only", False)):
        pairs = [(gold[r["id"]], predicted_countries(r, use_dateline)) for r in rows]
        results[name] = set_metrics(pairs)
    for r in rows:
        g, p = gold[r["id"]], predicted_countries(r)
        if g != p:
            per_article.append({
                "id": r["id"], "gold": sorted(g), "predicted": sorted(p),
                "false_positives": {c: _sources(r, c) for c in sorted(p - g)},
                "false_negatives": sorted(g - p), "dateline": r["dateline"],
            })
    main = results["text_and_dateline"]["per_label"]
    report = {
        "seed": PLACE_SEED, "sample_size": len(rows),
        "scheme": "Reuters PLACES codes; predicted country names mapped with TO_REUTERS",
        "primary": "text_and_dateline",
        "results": results,
        "top_false_positives": sorted(((k, v["fp"]) for k, v in main.items() if v["fp"]), key=lambda x: -x[1])[:15],
        "top_false_negatives": sorted(((k, v["fn"]) for k, v in main.items() if v["fn"]), key=lambda x: -x[1])[:15],
        "articles_with_errors": len(per_article),
    }
    (OUT_DIR / "place_results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    _write_jsonl(OUT_DIR / "place_errors.jsonl", per_article)
    _print_summary("Places", {k: {"micro": v["micro"], "macro": v["macro"]} for k, v in results.items()})
    return report


def _sources(row: dict, code: str) -> list[str]:
    """The surface texts (or the dateline) that produced a predicted country."""
    texts = sorted({g["text"] for g in row["georeferences"] if g["country"] and reuters_code(g["country"]) == code})
    if row["dateline_country"] and reuters_code(row["dateline_country"]) == code:
        texts.append("[dateline]")
    return texts


# ---------------------------------------------------------------- time

def sample_time_ids(articles: list[dict], seed: int = TIME_SEED, size: int = TIME_SAMPLE) -> list[str]:
    """Seeded sample of articles with any title or body text, without the handout article."""
    pool = sorted((a["id"] for a in articles if (a["title"] + a["content"]).strip() and a["id"] != HANDOUT_ID),
                  key=int)
    return sorted(random.Random(seed).sample(pool, size), key=int)


def time_sheet(force: bool = False) -> Path:
    """Write the blank annotation file and a readable copy of the articles."""
    path = OUT_DIR / "temporal_annotations.json"
    if path.exists() and not force:
        sys.exit(f"{path} exists; it may hold annotations. Use --force to overwrite it.")
    articles = {a["id"]: a for a in _articles()}
    ids = sample_time_ids(list(articles.values()))
    entries = [{"id": i, "date": articles[i]["date"], "required_check": i == HANDOUT_ID,
                "annotator": "", "reviewed": False, "expressions": []} for i in ids + [HANDOUT_ID]]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"seed": TIME_SEED, "articles": entries}, indent=2) + "\n", encoding="utf-8")
    lines = ["# Temporal annotation articles", "",
             f"Sample of {TIME_SAMPLE} articles (seed {TIME_SEED}) and the handout article. "
             "Annotate them in `temporal_annotations.json`; see the guidelines in README.md.", ""]
    for entry in entries:
        a = articles[entry["id"]]
        tag = " (required handout check, scored separately)" if entry["required_check"] else ""
        lines += [f"## NEWID {a['id']}{tag}", "", f"Published: {a['date']}  ", f"Dateline: {a['dateline']}", "",
                  f"**{a['title']}**", "", a["content"] or "_(no body)_", ""]
    (OUT_DIR / "temporal_articles.md").write_text("\n".join(lines), encoding="utf-8")
    write_annotator_data(articles, ids)
    print(f"Wrote {len(entries)} blank entries to {path.relative_to(ROOT)} and temporal_articles.md")
    return path


def annotator_data(articles: dict, ids: list[str]) -> dict:
    """The sampled articles for temporal_annotator.html: text only, no extractor output."""
    fields = ("id", "date", "dateline", "title", "content")
    return {"seed": TIME_SEED,
            "articles": [{**{k: articles[i][k] for k in fields}, "required_check": i == HANDOUT_ID}
                         for i in ids + [HANDOUT_ID]]}


def write_annotator_data(articles: Optional[dict] = None, ids: Optional[list[str]] = None) -> Path:
    """
    Generate the offline annotation page's article data for the selected IDs; sample
    from the corpus when none are supplied.
    """
    if articles is None:
        articles = {a["id"]: a for a in _articles()}
    if ids is None:
        ids = sample_time_ids(list(articles.values()))
    path = OUT_DIR / "temporal_annotator_data.js"
    data = json.dumps(annotator_data(articles, ids), ensure_ascii=False, indent=1).replace("</", "<\\/")
    path.write_text("// Generated by `python -m evaluation.extraction_eval time-tool`.\n"
                    f"window.ANNOTATION_DATA = {data};\n", encoding="utf-8")
    print(f"Wrote {path.relative_to(ROOT)}")
    return path


def _norm(text: str) -> str:
    """Normalize case and spacing for the text-span comparison used by temporal evaluation."""
    return re.sub(r"\s+", " ", text).strip().lower()


def match_expressions(gold: list[dict], pred: list[dict]) -> tuple[list, list, list]:
    """Pair gold and predicted expressions by text.

    First exact matches (ignoring case and spacing), then overlaps where one
    text contains the other. Returns (pairs, missed gold, spurious predictions);
    each pair is (gold, pred, exact).
    """
    gold_left, pred_left, pairs = list(gold), list(pred), []
    # Consume matched pairs once: prefer exact surface matches before lenient substring overlaps.
    for exact in (True, False):
        for g in list(gold_left):
            for p in pred_left:
                gt, pt = _norm(g["text"]), _norm(p["text"])
                if (gt == pt) if exact else (gt in pt or pt in gt):
                    pairs.append((g, p, exact))
                    gold_left.remove(g)
                    pred_left.remove(p)
                    break
    return pairs, gold_left, pred_left


def temporal_metrics(items: list[tuple[list[dict], list[dict]]]) -> dict:
    """Detection and normalisation scores over (gold, predicted) expression lists.

    - strict detection: exact text match; lenient: one text contains the other.
    - normalisation accuracy: share of lenient pairs with the same start and end
      (and, separately, the same value).
    - correct: a lenient pair with the right start and end; its precision and
      recall show detection and normalisation together.
    """
    n_gold = n_pred = strict = lenient = bounds = value = 0
    for gold, pred in items:
        pairs, _, _ = match_expressions(gold, pred)
        n_gold += len(gold)
        n_pred += len(pred)
        strict += sum(1 for _, _, exact in pairs if exact)
        lenient += len(pairs)
        bounds += sum(1 for g, p, _ in pairs if (g["start"], g["end"]) == (p["start"], p["end"]))
        value += sum(1 for g, p, _ in pairs if g["value"] == p["value"])

    return {"gold": n_gold, "predicted": n_pred,
            "detection_strict": _prf(strict, n_pred, n_gold), "detection_lenient": _prf(lenient, n_pred, n_gold),
            "normalisation_bounds_accuracy": _ratio(bounds, lenient),
            "normalisation_value_accuracy": _ratio(value, lenient),
            "correct": _prf(bounds, n_pred, n_gold)}


def validate_annotations(entries: list[dict], articles: dict) -> list[str]:
    """Problems that would make the scores meaningless, such as typos in texts or dates."""
    problems = []
    for entry in entries:
        a = articles[entry["id"]]
        text = _norm(f"{a['title']}\n{a['content']}")
        if entry.get("date") != a["date"]:
            problems.append(f"{entry['id']}: publication date does not match the article")
        if entry.get("reviewed") is not True:
            problems.append(f"{entry['id']}: not marked reviewed")
        elif not isinstance(entry.get("annotator"), str) or not entry["annotator"].strip():
            problems.append(f"{entry['id']}: missing annotator")
        if not isinstance(entry.get("expressions"), list):
            problems.append(f"{entry['id']}: expressions must be a list")
            continue
        for e in entry["expressions"]:
            if (not isinstance(e, dict) or set(e) != {"text", "value", "start", "end"}
                    or any(not isinstance(v, str) for v in e.values())):
                problems.append(f"{entry['id']}: needs exactly text, value, start, end as strings")
                continue
            where = f"{entry['id']} {e['text']!r}"
            if not _norm(e["text"]) or _norm(e["text"]) not in text:
                problems.append(f"{where}: text not found in the article")
            try:
                start, end = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
                if start.isoformat() != e["start"] or end.isoformat() != e["end"]:
                    raise ValueError("Expected ISO date")
                if start > end:
                    problems.append(f"{where}: start after end")
            except ValueError:
                problems.append(f"{where}: start/end must be YYYY-MM-DD")
            value = e["value"]
            try:
                if not re.fullmatch(r"\d{4}(-\d\d(-\d\d)?)?", value):
                    raise ValueError("Expected year, month or day")
                date.fromisoformat(value + {4: "-01-01", 7: "-01", 10: ""}[len(value)])
            except ValueError:
                problems.append(f"{where}: value must be a valid YYYY, YYYY-MM or YYYY-MM-DD")
    return problems


def time_score() -> dict:
    """
    Verify the seed-43 manual annotations, run extraction using the original article
    dates, and save separate sample and handout-check metrics plus error examples.
    """
    from src.extraction.temporal import extract_article_temporal

    path = OUT_DIR / "temporal_annotations.json"
    if not path.exists():
        sys.exit("Run time-sheet first, then annotate.")
    sheet = json.loads(path.read_text(encoding="utf-8"))
    entries = sheet["articles"]
    articles = {a["id"]: a for a in _articles()}
    expected = sample_time_ids(list(articles.values())) + [HANDOUT_ID]
    if (sheet.get("seed") != TIME_SEED or [e["id"] for e in entries] != expected or
            any(e.get("required_check") is not (e["id"] == HANDOUT_ID) for e in entries)):
        sys.exit("The annotation file must contain the seed-43 sample and separate handout article.")
    problems = validate_annotations(entries, articles)
    if problems:
        sys.exit("Fix the annotations first:\n  " + "\n  ".join(problems))

    scored, errors = {"sample": [], "handout": []}, []
    for entry in entries:
        gold = entry["expressions"]
        pred = [{k: e[k] for k in ("text", "value", "start", "end")}
                for e in extract_article_temporal(articles[entry["id"]])]
        scored["handout" if entry["required_check"] else "sample"].append((gold, pred))
        pairs, missed, spurious = match_expressions(gold, pred)
        wrong = [{"gold": g, "predicted": p} for g, p, _ in pairs if (g["start"], g["end"]) != (p["start"], p["end"])]
        partial = [{"gold": g["text"], "predicted": p["text"]} for g, p, exact in pairs if not exact]
        if missed or spurious or wrong or partial:
            errors.append({"id": entry["id"], "date": entry["date"], "missed": missed, "spurious": spurious,
                           "wrong_normalisation": wrong, "partial_span": partial})
    report = {
        "seed": TIME_SEED, "articles": len(scored["sample"]),
        "articles_with_expressions": sum(1 for gold, _ in scored["sample"] if gold),
        "annotators": sorted({e["annotator"] for e in entries if e["annotator"]}),
        "sample": temporal_metrics(scored["sample"]),
        "handout_article": temporal_metrics(scored["handout"]),
        "articles_with_errors": len(errors),
    }
    (OUT_DIR / "temporal_results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "temporal_errors.json").write_text(json.dumps(errors, indent=2, ensure_ascii=False) + "\n",
                                                  encoding="utf-8")
    _print_summary("Time", {"sample": report["sample"], "handout_article": report["handout_article"]})
    return report


def _print_summary(title: str, data: dict) -> None:
    """Print a labelled JSON summary for terminal review."""
    print(title)
    print(json.dumps(data, indent=2))


def main(argv: Optional[list[str]] = None) -> None:
    """
    Dispatch the selected place or temporal evaluation command, with explicit force for
    overwriting protected annotation/prediction files.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["places-predict", "places-score", "time-sheet", "time-tool", "time-score"])
    parser.add_argument("--force", action="store_true", help="overwrite frozen predictions or the annotation sheet")
    args = parser.parse_args(argv)
    if args.command == "places-predict":
        places_predict(args.force)
    elif args.command == "places-score":
        places_score()
    elif args.command == "time-sheet":
        time_sheet(args.force)
    elif args.command == "time-tool":
        write_annotator_data()
    else:
        time_score()


if __name__ == "__main__":
    main()
