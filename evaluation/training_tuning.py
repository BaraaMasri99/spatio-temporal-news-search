"""Try 36 configurations on training queries and score them using completed judgments."""

import argparse
import csv
import hashlib
import os
from pathlib import Path
from statistics import mean
import sys
from unittest.mock import patch

from dotenv import load_dotenv
from elasticsearch import Elasticsearch

from evaluation import retrieval_eval as ev
from evaluation.retrieval_metrics import ndcg_at_10
from src.extraction import geocoder
from src.retrieval import ranking
from src.retrieval.query_analyzer import analyze_query

ROOT = ev.ROOT / "data/processed/retrieval_training"
# Four weight sets x three time scales x three distance scales give 36 training configurations.
GRID = [
    # Pair the four signal names with their weights and try every scale combination.
    {"weights": dict(zip(("bm25", "semantic", "temporal", "spatial"), weights)),
     "temporal_scale_days": days, "spatial_scale_km": km}
    for weights in ((.40, .30, .15, .15), (.50, .20, .15, .15),
                    (.30, .30, .20, .20), (.40, .20, .20, .20))
    for days in (7, 3, 14)
    for km in (500, 250, 1000)
]


def training_queries():
    """Load and check the four fixed training queries T1-T4."""
    queries = ev.read_json(ev.TRAINING_FILE)
    fixed = ev.read_json(ev.TRAINING_FILE.with_name("tuning_record.example.json"))["training_queries"]
    if queries != fixed or [q["id"] for q in queries] != ["T1", "T2", "T3", "T4"]:
        raise ValueError("Expected exactly the documented training tuples T1–T4")
    return queries


def rank_tuple(client, query):
    """Get each variant's candidates once. Rank D with every weight and scale setting."""
    normalized = analyze_query(ev.query_tuple(query))
    if normalized["warnings"]:
        raise ValueError(normalized["warnings"])
    rankings = {}
    for variant in "ABCD":
        candidates, vector = ranking.collect_candidates(client, normalized, variant, ranking.INDEX_NAME)
        # Reuse the same candidates while trying different weights and scales.
        configs = GRID if variant == "D" else GRID[:1]
        for number, cfg in enumerate(configs, 1):
            # Use the trial settings only inside this with block.
            with patch.multiple(ranking, WEIGHTS=cfg["weights"], TEMPORAL_SCALE=cfg["temporal_scale_days"],
                                SPATIAL_SCALE=cfg["spatial_scale_km"]):
                results = ranking.rank_candidates(candidates, vector, variant, query=normalized)
            # Name each D configuration using two digits, such as D01.
            key = f"D{number:02}" if variant == "D" else variant
            rankings[key] = [[r["id"], r["score"]] for r in results]
    return {"normalized": normalized, "rankings": rankings}


def pool_pairs(results):
    """Combine the top 20 from each configuration and sort unique IDs."""
    # Take the unique top-20 article IDs across every configuration for each query.
    return [(qid, aid) for qid, result in results.items()
            for aid in sorted({aid for ranks in result["rankings"].values()
                               for aid, _ in ranks[:ev.POOL_DEPTH]}, key=int)]


def fetch_pool(client, pairs):
    """Read the full article text for the selected IDs from Elasticsearch."""
    # Fetch each unique article once, even if it appears in several query pools.
    ids = sorted({aid for _, aid in pairs}, key=int)
    docs = client.mget(index=ranking.INDEX_NAME, ids=ids,
                       source_includes=["id", "title", "date", "dateline", "content"])["docs"]
    articles = {}
    for doc in docs:
        if not doc.get("found") or doc["_source"]["id"] != doc["_id"]:
            raise ValueError(f"Missing or mismatched article {doc['_id']}")
        articles[doc["_id"]] = doc["_source"]
    if set(articles) != set(ids):
        raise ValueError("Incomplete indexed article response")
    return [{"query_id": qid, "article_id": aid, **articles[aid]} for qid, aid in pairs]


def template(run, pool):
    """Create blank training judgment rows using the shared CSV format."""
    return ev.judgment_rows(run, pool, pool)


def prepare(directory):
    """Save the training rankings, top-20 pool, and blank judgment files after checking the index and GeoNames data."""
    if directory.exists():
        raise ValueError("Use a new run name to preserve existing work")
    queries = training_queries()
    gazetteer = ev.read_json(geocoder.GAZETTEER_INFO)
    with geocoder.GAZETTEER.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != gazetteer["gazetteer_sha256"]:
            raise ValueError("Gazetteer checksum mismatch")
    load_dotenv(ev.ROOT / ".env")
    with Elasticsearch(os.environ["ELASTICSEARCH_URL"], request_timeout=60, max_retries=0) as client:
        index = ev._index_metadata(client)
        metadata = {**ev._revision(), "index": index, "gazetteer": gazetteer,
                    "python": sys.version.split()[0], "model": ev.MODEL_NAME,
                    "model_revision": ev.MODEL_REVISION, "pool_depth": ev.POOL_DEPTH,
                    "candidate_limit": ev.query_builder.CANDIDATE_LIMIT,
                    "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        if not metadata["git_commit"]:
            raise ValueError("Cannot establish Git revision")
        results = {}
        for q in queries:
            results[q["id"]] = rank_tuple(client, q)
            print(q["id"], "pooled pairs:", len(pool_pairs({q["id"]: results[q["id"]]})), flush=True)
        pool = fetch_pool(client, pool_pairs(results))
        if ev._index_metadata(client) != index:
            raise RuntimeError("Index identity changed during training retrieval")

    run = {"metadata": metadata, "queries": queries, "grid": GRID, "results": results,
           "pool_sha256": ev._fingerprint(pool)}
    # Create a hash that identifies the exact saved training experiment.
    run["run_id"] = ev._fingerprint(run)
    rows = template(run, pool)
    directory.mkdir(parents=True, exist_ok=False)
    ev.write_json(directory / "rankings.json", run)
    ev.write_json(directory / "pool.json", pool)
    ev.write_judgments(directory / "judgments.csv", rows)
    ev.write_judgments(directory / "Baraa-all.csv", rows)
    print(directory, len(rows), "pairs", run["run_id"])


def load_run(directory):
    """Load the saved training run and check its hash, queries, grid and pool."""
    run = ev.read_json(directory / "rankings.json")
    pool = ev.read_json(directory / "pool.json")
    run_id = run.pop("run_id")
    if (run_id != ev._fingerprint(run) or run["pool_sha256"] != ev._fingerprint(pool)
            or run["grid"] != GRID or run["queries"] != training_queries()
            or pool_pairs(run["results"]) != [(p["query_id"], p["article_id"]) for p in pool]):
        raise ValueError("Frozen training run or pool mismatch")
    run["run_id"] = run_id
    return run, pool


def import_grades(paths, run, pool):
    # Verify the blind article/query context too, including swapped valid IDs.
    """Read completed grades after checking the original query and article fields."""
    # Use a dictionary keyed by query ID and article ID to check imported rows.
    expected = {(r["query_id"], r["article_id"]): r for r in template(run, pool)}
    editable = {"grade", "annotator", "reviewer", "notes"}
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if tuple(reader.fieldnames or ()) != ev.JUDGMENT_COLUMNS:
                raise ValueError(f"Keep original CSV columns in {path}")
            for row in reader:
                key = (row["query_id"], row["article_id"])
                if (None in row or key not in expected or
                        any(row[k] != v for k, v in expected[key].items() if k not in editable)):
                    raise ValueError(f"Mismatched run, query or article: {key}")
                if not (row["annotator"] or "").strip():
                    raise ValueError(f"Missing annotator provenance: {key}")
    return ev.load_judgments(paths, pool, run["run_id"])


def measure(results, grades):
    """Find mean nDCG@10 for each configuration. Choose the first highest score."""
    scores = []
    for i, config in enumerate(GRID, 1):
        key = f"D{i:02}"
        # Calculate nDCG@10 for each training query using this configuration.
        per_query = {qid: ndcg_at_10([aid for aid, _ in result["rankings"][key]], grades[qid])
                     for qid, result in results.items()}
        scores.append({"configuration": key, "parameters": config, "per_query": per_query,
                       "mean_ndcg_at_10": mean(per_query.values())})
    # max selects the first equal maximum, so the declared grid order resolves tuning ties.
    return scores, max(scores, key=lambda s: s["mean_ndcg_at_10"])


def score(directory, paths, methodology=None):
    """Score the saved training rankings and write the proposed settings."""
    run, pool = load_run(directory)
    if methodology is not None:
        if (not isinstance(methodology, dict) or methodology.get("method") != "AI-assisted training evaluation"
                or methodology.get("run_id") != run["run_id"] or len(paths) != 1
                or hashlib.sha256(paths[0].read_bytes()).hexdigest() != methodology.get("judgments_sha256")
                or not methodology.get("approval")):
            raise ValueError("AI-assisted methodology must identify the approved training run and exact combined CSV")
    for name in ("scores.json", "proposed_tuning_record.json"):
        if (directory / name).exists():
            raise FileExistsError(f"Preserving existing training evidence: {directory / name}")
    grades = import_grades(paths, run, pool)
    scores, best = measure(run["results"], grades)
    report = {"run_id": run["run_id"], "pool_sizes": {q: len(g) for q, g in grades.items()},
              "judgments": grades, "scores": scores, "first_best": best["configuration"]}
    proposal = {"training_queries": run["queries"], "selected_parameters": best["parameters"],
                "training_mean_ndcg_at_10": best["mean_ndcg_at_10"],
                "evidence": f"{directory.relative_to(ev.ROOT).as_posix()}/scores.json (run {run['run_id']})"}
    if methodology is not None:
        report["methodology"] = methodology
        proposal["methodology"] = methodology
    ev.write_json(directory / "scores.json", report)
    ev.write_json(directory / "proposed_tuning_record.json", proposal)
    print("Training report and proposal saved for team review in", directory)


def main():
    """Choose between preparing a training run and scoring its judgments."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "score"):
        cmd = commands.add_parser(name, aliases=["pool"] if name == "prepare" else [])
        cmd.add_argument("--run", default="run01")
        if name == "score":
            cmd.add_argument("--judgments", type=Path, nargs="+", required=True)
            confirmation = cmd.add_mutually_exclusive_group(required=True)
            confirmation.add_argument("--human-reviewed", action="store_true",
                                      help="Confirm the supplied grades are reviewed human judgments")
            confirmation.add_argument("--ai-assisted-methodology", type=Path,
                                      help="Path to the approved AI-assisted training methodology and CSV fingerprint")
    args = parser.parse_args()
    if not args.run.isidentifier():
        parser.error("Use a simple run name such as run01")
    directory = ROOT / args.run
    if args.command in ("prepare", "pool"):
        prepare(directory)
    else:
        methodology = ev.read_json(args.ai_assisted_methodology) if args.ai_assisted_methodology else None
        if args.ai_assisted_methodology and not isinstance(methodology, dict):
            parser.error("AI-assisted scoring requires a methodology JSON object")
        score(directory, args.judgments, methodology)


if __name__ == "__main__":
    main()
