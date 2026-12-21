"""Measure place and time extraction quality (SCRUMIR-22).

Run from the repository root:
    python -m evaluation.extraction_eval places-predict
    python -m evaluation.extraction_eval places-score
    python -m evaluation.extraction_eval time-sheet
    python -m evaluation.extraction_eval time-tool
    python -m evaluation.extraction_eval time-score

Places: sample 500 articles with Reuters PLACES labels using seed 42.
Save predictions before comparing them with the original country labels.
Report micro and macro precision, recall and F1.

Time: sample 50 articles using seed 43 and add article 1 as a separate check.
People label the original text without seeing the extractor results.
Compare the manual labels with the extractor's output.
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
    """Convert a country name to its Reuters label."""
    return TO_REUTERS.get(country, country.replace(" ", "-"))


def _articles() -> list[dict]:
    """Read all articles using the Reuters parser."""
    return list(parse_reuters(RAW_DIR))


def _write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    """Save one JSON record on each line of the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def _read_jsonl(path: Path) -> list[dict]:
    """Read the saved JSON records, skipping empty lines."""
    with open(path, encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


# ---------------------------------------------------------------- places

def sample_place_ids(articles: list[dict], seed: int = PLACE_SEED, size: int = PLACE_SAMPLE) -> list[str]:
    """Randomly choose article IDs with PLACES labels using a fixed seed."""
    # Create a sorted list of article IDs with Reuters country labels.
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
    """Return unique predicted country codes, with the dateline if requested."""
    # Use a set so repeated country mentions count only once per article.
    countries = {g["country"] for g in row["georeferences"] if g["country"]}
    if use_dateline and row["dateline_country"]:
        countries.add(row["dateline_country"])
    return {reuters_code(c) for c in countries}


def set_metrics(pairs: list[tuple[set, set]]) -> dict:
    """Calculate micro and macro precision, recall and F1.

    Micro uses all article-country matches together.
    Macro averages the scores of individual country labels.
    Use zero for undefined precision or recall.
    """
    tp, fp, fn = Counter(), Counter(), Counter()
    for gold, pred in pairs:
        # Count true positives from countries found in both sets.
        tp.update(gold & pred)
        # Count false positives and false negatives using the differences between sets.
        fp.update(pred - gold)
        fn.update(gold - pred)
    per_label, raw = {}, []
    # Calculate scores for every country appearing in either reference or predictions.
    for label in sorted(set(tp) | set(fp) | set(fn)):
        p = tp[label] / (tp[label] + fp[label]) if tp[label] + fp[label] else 0.0
        r = tp[label] / (tp[label] + fn[label]) if tp[label] + fn[label] else 0.0
        # Calculate F1 from precision and recall, keeping full precision for macro averaging.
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
    """Divide and round the value. Return zero if the denominator is zero."""
    return round(a / b, 4) if b else 0.0


def _prf(hits: int, predicted: int, gold: int) -> dict:
    """Precision, recall and F1 from counts, rounded only at the end."""
    p = hits / predicted if predicted else 0.0
    r = hits / gold if gold else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)}


def places_predict(force: bool = False) -> Path:
    """Sample articles, hide the labels and save the place predictions."""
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
    """Compare saved predictions with Reuters country labels and report errors."""
    path = OUT_DIR / "place_predictions.jsonl"
    if not path.exists():
        sys.exit("Run places-predict first.")
    rows = _read_jsonl(path)
    # Build a dictionary of the true Reuters country labels by article ID.
    gold = {a["id"]: set(a["places"]) for a in _articles()}
    expected = sample_place_ids([{"id": i, "places": p} for i, p in gold.items()])
    if [r["id"] for r in rows] != expected:
        sys.exit("The frozen predictions are not the seed-42 sample; run places-predict --force.")

    results, per_article = {}, []
    for name, use_dateline in (("text_and_dateline", True), ("text_only", False)):
        # Pair each article's real labels with its predicted countries.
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
    """Find the original place names or dateline that produced a country prediction."""
    texts = sorted({g["text"] for g in row["georeferences"] if g["country"] and reuters_code(g["country"]) == code})
    if row["dateline_country"] and reuters_code(row["dateline_country"]) == code:
        texts.append("[dateline]")
    return texts


# ---------------------------------------------------------------- time

def sample_time_ids(articles: list[dict], seed: int = TIME_SEED, size: int = TIME_SAMPLE) -> list[str]:
    """Choose the seeded sample of articles with text, excluding article 1."""
    # Choose articles with text, leaving article 1 for the separate handout check.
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
    # Create blank manual annotations for the 50 sampled articles and article 1.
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
    """Return the source articles for manual annotation, with no extractor results."""
    fields = ("id", "date", "dateline", "title", "content")
    return {"seed": TIME_SEED,
            "articles": [{**{k: articles[i][k] for k in fields}, "required_check": i == HANDOUT_ID}
                         for i in ids + [HANDOUT_ID]]}


def write_annotator_data(articles: Optional[dict] = None, ids: Optional[list[str]] = None) -> Path:
    """Create the data used by the offline temporal annotation page."""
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
    """Clean text spacing and case before comparing expressions."""
    return re.sub(r"\s+", " ", text).strip().lower()


def match_expressions(gold: list[dict], pred: list[dict]) -> tuple[list, list, list]:
    """Match manual and predicted time phrases by their text.

    Try exact matches first, then phrases containing each other.
    Return matched pairs, missing phrases and extra predictions.
    """
    gold_left, pred_left, pairs = list(gold), list(pred), []
    # Match exact phrases first, then partial phrases. Each phrase can match only once.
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
    """Measure time detection and date accuracy.

    Strict detection requires the exact phrase.
    Lenient detection allows overlapping text.
    Date accuracy checks the start/end dates and normalized value.
    """
    n_gold = n_pred = strict = lenient = bounds = value = 0
    for gold, pred in items:
        pairs, _, _ = match_expressions(gold, pred)
        n_gold += len(gold)
        n_pred += len(pred)
        # Count exact phrase matches separately from partial phrase matches.
        strict += sum(1 for _, _, exact in pairs if exact)
        lenient += len(pairs)
        # Count pairs with both the correct start and end dates.
        bounds += sum(1 for g, p, _ in pairs if (g["start"], g["end"]) == (p["start"], p["end"]))
        value += sum(1 for g, p, _ in pairs if g["value"] == p["value"])

    return {"gold": n_gold, "predicted": n_pred,
            "detection_strict": _prf(strict, n_pred, n_gold), "detection_lenient": _prf(lenient, n_pred, n_gold),
            "normalisation_bounds_accuracy": _ratio(bounds, lenient),
            "normalisation_value_accuracy": _ratio(value, lenient),
            "correct": _prf(bounds, n_pred, n_gold)}


def validate_annotations(entries: list[dict], articles: dict) -> list[str]:
    """Check that the manual annotations use real article text and valid dates."""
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
    """Compare the completed manual annotations with extracted time expressions. Score the handout article separately."""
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
        # Keep the required handout article outside the 50-article sample scores.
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
    """Print a JSON summary in the terminal."""
    print(title)
    print(json.dumps(data, indent=2))


def main(argv: Optional[list[str]] = None) -> None:
    """Run the selected place or time evaluation command."""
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
