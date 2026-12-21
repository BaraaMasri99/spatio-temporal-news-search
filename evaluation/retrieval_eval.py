"""SCRUMIR-23: freeze independent A–D rankings, pool and score human judgments.

Run ``python -m evaluation.retrieval_eval --help`` from the repository root.
No retrieval or model loading occurs when importing this module.
"""

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import unicodedata

from dotenv import load_dotenv
from elastic_transport import TransportError
from elasticsearch import ApiError, Elasticsearch

from evaluation.retrieval_metrics import (
    average_precision_at_100, mean_average_precision_at_100, ndcg_at_10,
    precision_at_10, validate_grades, validate_ranks,
)
from src.extraction.embeddings import MODEL_NAME, MODEL_REVISION
from src.extraction.geocoder import GAZETTEER_INFO
from src.extraction.temporal import DEFAULT_QUERY_REFERENCE
from src.parsing.reuters_parser import parse_reuters
from src.retrieval import query_builder, ranking


ROOT = Path(__file__).resolve().parents[1]
QUERY_FILE = ROOT / "evaluation/queries.json"
TRAINING_FILE = ROOT / "evaluation/training_queries.json"
DEFAULT_RUN_DIR = ROOT / "data/processed/retrieval_eval/run02"
RAW_DIR = ROOT / "data/raw/reuters-21578"
VARIANTS = ("A", "B", "C", "D")
FIELDS = ("text", "time", "place")
POOL_DEPTH = 20
RETRIEVAL_DEPTH = 100
MANDATORY = (
    ("cocoa harvest", "February 1987", "Brazil"),
    ("oil prices OPEC", "last week of March 1987", "Persian Gulf"),
    ("interest rates", "", "Tokyo"),
    ("grain exports", "April 1987", ""),
    ("", "15 June 1987", "London"),
)
JUDGMENT_COLUMNS = ("run_id", "query_id", "article_id", "grade", "annotator", "reviewer", "notes",
                    "query_text", "query_time", "query_place", "title", "date", "dateline", "content")


def read_json(path: Path):
    """Read a saved query, tuning or evaluation artifact as UTF-8 JSON."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    """Save readable UTF-8 JSON with non-finite numeric values rejected."""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _fingerprint(data) -> str:
    """
    Hash a canonical JSON serialization to identify the exact run or judgments
    regardless of dictionary key order.
    """
    # Canonical JSON yields the same hash for the same data even when dictionary key order differs.
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def query_tuple(query: dict) -> dict:
    """Select the raw text/time/place fields without passing the query ID to retrieval."""
    return {field: query.get(field, "") for field in FIELDS}


def _canonical_tuple(query: dict) -> tuple[str, ...]:
    """Normalize Unicode, case and spaces for duplicate and training-overlap checks only."""
    return tuple(" ".join(unicodedata.normalize("NFKC", value).casefold().split())
                 for value in query_tuple(query).values())


def _validate_query_list(queries: list[dict], prefix: str) -> set[tuple[str, ...]]:
    """
    Check ordered IDs, optional string components and nonempty distinct tuples; return
    canonical tuples for set comparison.
    """
    if not isinstance(queries, list):
        raise ValueError("Query file must contain a list of tuples")
    seen = set()
    for number, query in enumerate(queries, 1):
        if (not isinstance(query, dict) or set(query) - {"id", *FIELDS}
                or query.get("id") != f"{prefix}{number}"):
            raise ValueError(f"Expected ordered query IDs {prefix}1, {prefix}2, ... and only text/time/place fields")
        if any(not isinstance(value, str) for value in query_tuple(query).values()):
            raise ValueError(f"{query['id']} query components must be strings")
        canonical = _canonical_tuple(query)
        if not any(canonical) or canonical in seen:
            raise ValueError(f"Empty or duplicate query tuple: {query['id']}")
        seen.add(canonical)
    return seen


def validate_query_sets(queries: list[dict], training: list[dict]) -> None:
    """
    Require exactly 15 evaluation tuples including the handout's Q1-Q5, at least three
    training tuples, and no canonical overlap between them.
    """
    evaluation_tuples = _validate_query_list(queries, "Q")
    training_tuples = _validate_query_list(training, "T")
    if len(queries) != 15:
        raise ValueError("Exactly 15 evaluation queries are required")
    for query, required in zip(queries, MANDATORY):
        if tuple(query_tuple(query).values()) != required:
            raise ValueError(f"{query['id']} must match the mandatory tuple in AGENTS.md")
    if len(training) < 3:
        raise ValueError("Use at least three separate training queries")
    # Disjoint canonical tuples prevent direct reuse of training queries as evaluation queries.
    if evaluation_tuples & training_tuples:
        raise ValueError("Training and evaluation query tuples must be disjoint")


def ranking_parameters() -> dict:
    """Capture actual parameters, never change the ranking configuration here."""
    return {"weights": dict(ranking.WEIGHTS), "temporal_scale_days": ranking.TEMPORAL_SCALE,
            "spatial_scale_km": ranking.SPATIAL_SCALE, "candidate_limit_per_signal": query_builder.CANDIDATE_LIMIT,
            "pool_depth": POOL_DEPTH, "retrieval_depth": RETRIEVAL_DEPTH,
            "model": MODEL_NAME, "model_revision": MODEL_REVISION, "reference_date": DEFAULT_QUERY_REFERENCE}


def validate_tuning_record(record: dict, training: list[dict], parameters: dict) -> None:
    """Require a separately measured training selection matching the run."""
    if not isinstance(record, dict) or record.get("training_queries") != training:
        raise ValueError("Tuning record must identify the exact separate training tuples")
    selected = {key: parameters[key] for key in ("weights", "temporal_scale_days", "spatial_scale_km")}
    if record.get("selected_parameters") != selected:
        raise ValueError("Selected tuning parameters do not match the ranking configuration")
    score = record.get("training_mean_ndcg_at_10")
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError("Tuning record requires a measured training mean nDCG@10")
    evidence = record.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("Record where the training judgments and grid-search results are saved")


def _rank_ids(result: dict) -> list[str]:
    """
    Extract unique numeric-string Reuters IDs and verify the saved list contains the
    complete top 100 or all available ranks.
    """
    ids = [article["id"] for article in result["results"]]
    validate_ranks(ids)
    if any(not article_id.isascii() or not article_id.isdecimal() for article_id in ids):
        raise ValueError("Reuters article IDs must be numeric strings")
    total = result["total"]
    if type(total) is not int or total < 0 or len(ids) != min(total, RETRIEVAL_DEPTH):
        raise ValueError("Ranking must contain its complete top 100 (or all available results)")
    return ids


def retrieve_rankings(queries: list[dict], search_fn=None) -> dict:
    """Request 100 results once per query and variant; keep their order intact."""
    search_fn = ranking.search if search_fn is None else search_fn
    rankings = {}
    for query in queries:
        qid = query["id"]
        rankings[qid] = {}
        for variant in VARIANTS:
            result = search_fn(query_tuple(query), variant, RETRIEVAL_DEPTH)
            _rank_ids(result)
            if qid == "Q5" and variant in ("A", "B") and result["results"]:
                raise ValueError(f"{qid}/{variant} must have no results")
            rankings[qid][variant] = result
    return rankings


def build_pool(queries: list[dict], rankings: dict) -> list[dict]:
    """Union each variant's top 20 by article ID, recording its original rank."""
    if set(rankings) != {query["id"] for query in queries}:
        raise ValueError("Rankings must cover every query")
    rows = []
    for query in queries:
        qid = query["id"]
        if set(rankings[qid]) != set(VARIANTS):
            raise ValueError(f"{qid} must contain all four independent rankings")
        pooled = {}
        for variant in VARIANTS:
            result = rankings[qid][variant]
            _rank_ids(result)
            if qid == "Q5" and variant in ("A", "B") and result["results"]:
                raise ValueError(f"{qid}/{variant} must have no results")
            for rank, hit in enumerate(result["results"][:POOL_DEPTH], 1):
                article_id = hit["id"]
                row = pooled.setdefault(article_id, {"query_id": qid, "article_id": article_id,
                                                     "title": hit["title"], "date": hit["date"], "retrieved_by": {}})
                if row["title"] != hit["title"] or row["date"] != hit["date"]:
                    raise ValueError(f"Inconsistent article metadata for {qid}/{article_id}")
                # One shared human grade per query/article; retain which variant retrieved it for analysis.
                row["retrieved_by"][variant] = rank
        rows.extend(pooled[article_id] for article_id in sorted(pooled, key=int))
    return rows


def create_run(queries: list[dict], training: list[dict], metadata: dict, tuning_record: dict | None,
               search_fn=None) -> dict:
    """
    Validate query sets and optional tuning evidence, retrieve independent A-D rankings,
    check that parameters stayed fixed and fingerprint the saved run.
    """
    validate_query_sets(queries, training)
    parameters = ranking_parameters()
    if tuning_record is not None:
        validate_tuning_record(tuning_record, training, parameters)
    rankings = retrieve_rankings(queries, search_fn)
    if ranking_parameters() != parameters:
        raise RuntimeError("Ranking parameters changed during retrieval")
    run = {"schema_version": 1, "queries": queries, "training_queries": training,
           "parameters": parameters, "tuning_record": tuning_record, "metadata": metadata, "rankings": rankings}
    run["run_id"] = _fingerprint(run)
    return run


def validate_run(run: dict) -> list[dict]:
    """
    Verify the frozen run fingerprint, compatible depths and tuning record, then
    reconstruct its pooled judgments from the saved rankings.
    """
    if run.get("schema_version") != 1 or run.get("run_id") != _fingerprint({k: v for k, v in run.items() if k != "run_id"}):
        raise ValueError("Run fingerprint mismatch; use an unchanged saved rankings file")
    validate_query_sets(run["queries"], run["training_queries"])
    if run["parameters"]["pool_depth"] != POOL_DEPTH or run["parameters"]["retrieval_depth"] != RETRIEVAL_DEPTH:
        raise ValueError("Saved run uses incompatible depths")
    if run["tuning_record"] is not None:
        validate_tuning_record(run["tuning_record"], run["training_queries"], run["parameters"])
    return build_pool(run["queries"], run["rankings"])


def judgment_rows(run: dict, pool: list[dict], articles) -> list[dict]:
    """Blank, variant-blind rows with full source text for manual judgments."""
    needed = {row["article_id"] for row in pool}
    source = {article["id"]: article for article in articles if article["id"] in needed}
    if set(source) != needed:
        raise ValueError("Some pooled IDs are missing from the source Reuters collection")
    queries = {query["id"]: query for query in run["queries"]}
    rows = []
    for item in pool:
        article = source[item["article_id"]]
        if article["title"] != item["title"] or article["date"] != item["date"]:
            raise ValueError(f"Source/index metadata differs for article {item['article_id']}")
        query = query_tuple(queries[item["query_id"]])
        rows.append({"run_id": run["run_id"], "query_id": item["query_id"], "article_id": item["article_id"],
                     "grade": "", "annotator": "", "reviewer": "", "notes": "",
                     "query_text": query["text"], "query_time": query["time"], "query_place": query["place"],
                     "title": article["title"], "date": article["date"], "dateline": article["dateline"], "content": article["content"]})
    return rows


def write_judgments(path: Path, rows: list[dict]) -> None:
    """
    Create a new UTF-8 CSV with a fixed column order for a human judgment batch;
    exclusive creation protects current work.
    """
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=JUDGMENT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def load_judgments(paths: list[Path], pool: list[dict], run_id: str) -> dict:
    """Import one adjudicated label per pool pair; blanks remain unreviewed."""
    expected = {(item["query_id"], item["article_id"]) for item in pool}
    seen = set()
    judgments = {}
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            fields = reader.fieldnames or []
            if len(fields) != len(set(fields)) or not {"run_id", "query_id", "article_id", "grade"} <= set(fields):
                raise ValueError(f"Missing or duplicate judgment columns in {path.name}")
            for row in reader:
                key = (row["query_id"], row["article_id"])
                if row["run_id"] != run_id:
                    raise ValueError(f"Judgment belongs to another run: {key}")
                if key not in expected or key in seen:
                    raise ValueError(f"Unknown or duplicate judgment: {key}")
                seen.add(key)
                grade = (row["grade"] or "").strip()
                # A blank label is unfinished work. Grade 0 is an explicit judgment of irrelevance.
                if not grade:
                    continue
                if grade not in ("0", "1", "2"):
                    raise ValueError(f"Invalid grade for {key}: expected 0, 1 or 2")
                judgments.setdefault(key[0], {})[key[1]] = int(grade)
    _require_complete(pool, judgments)
    return judgments


def _require_complete(pool: list[dict], judgments: dict) -> None:
    """
    Require exactly one valid grade for every pooled query/article pair before computing
    reported retrieval effectiveness.
    """
    expected = {(item["query_id"], item["article_id"]) for item in pool}
    for grades in judgments.values():
        validate_grades(grades)
    actual = {(qid, article_id) for qid, grades in judgments.items() for article_id in grades}
    if actual - expected:
        raise ValueError("Judgments contain articles outside the shared top-20 pool")
    if expected - actual:
        raise ValueError(f"Incomplete judgments: {len(expected - actual)} of {len(expected)} pool rows still unjudged")
    if not actual:
        raise ValueError("No human judgments are available")


def evaluate_run(run: dict, judgments: dict) -> dict:
    """
    Score each variant's saved top-100 rankings using one shared complete pool of human
    grades. Return per-query and aggregate metrics, D-minus-A comparisons, Q1-Q5
    examples and run provenance.

    This consumes frozen rankings and never selects new candidates or tunes parameters.
    """
    pool = validate_run(run)
    _require_complete(pool, judgments)
    if run["tuning_record"] is None:
        raise ValueError("Experimental preview: freeze training parameters before generating the judgment pool")
    query_ids = [query["id"] for query in run["queries"]]
    qrels = {qid: judgments.get(qid, {}) for qid in query_ids}
    variants = {}
    for variant in VARIANTS:
        ranks = {qid: _rank_ids(run["rankings"][qid][variant]) for qid in query_ids}
        per_query = {}
        for qid, ids in ranks.items():
            grades = qrels[qid]
            per_query[qid] = {"precision_at_10": precision_at_10(ids, grades),
                              "ap_at_100": average_precision_at_100(ids, grades),
                              "ndcg_at_10": ndcg_at_10(ids, grades), "retrieved": len(ids),
                              "unjudged_at_100": sum(article_id not in grades for article_id in ids),
                              "warnings": run["rankings"][qid][variant]["warnings"]}
        variants[variant] = {"precision_at_10": sum(row["precision_at_10"] for row in per_query.values()) / len(query_ids),
                             "map_at_100": mean_average_precision_at_100(ranks, qrels),
                             "ndcg_at_10": sum(row["ndcg_at_10"] for row in per_query.values()) / len(query_ids),
                             "per_query": per_query}
    return {"run_id": run["run_id"], "parameters": run["parameters"], "metadata": run["metadata"],
            "queries": run["queries"], "training_queries": run["training_queries"], "tuning_record": run["tuning_record"],
            "judgment_sha256": _fingerprint(qrels), "judged_pairs": len(pool),
            "relevance_protocol": {"grades": {"0": "irrelevant", "1": "partly relevant", "2": "fully relevant"},
                                   "binary_relevant_grades": [1, 2], "outside_pool_grade": 0,
                                   "ndcg_gain": "2^grade - 1", "ndcg_discount": "log2(rank + 1)"},
            "pool_sizes": {qid: len(qrels[qid]) for qid in query_ids},
            "relevant_in_pool": {qid: sum(grade >= 1 for grade in qrels[qid].values()) for qid in query_ids},
            "variants": variants,
            "D_minus_A": {key: variants["D"][key] - variants["A"][key] for key in ("precision_at_10", "map_at_100", "ndcg_at_10")},
            "Q1_Q5_top_10": {qid: {variant: run["rankings"][qid][variant]["results"][:10] for variant in VARIANTS} for qid in query_ids[:5]},
            "limitations": "Unjudged documents outside the shared pool score zero. Results are pool-dependent; MAP is evaluated at depth 100."}


def _index_metadata(client) -> dict:
    """Read the live index identity only after checking its expected version and full document count."""
    version = client.info()["version"]["number"]
    index = ranking.INDEX_NAME
    count = client.count(index=index)["count"]
    if version != "8.19.26" or count != 21578:
        raise RuntimeError(f"Evaluation requires Elasticsearch 8.19.26 and 21,578 articles; got {version}, {count}")
    uuid = client.indices.get_settings(index=index)[index]["settings"]["index"]["uuid"]
    return {"name": index, "uuid": uuid, "count": count, "elasticsearch_version": version}


def _revision() -> dict:
    """Record the Git commit and whether tracked files were modified, when Git is available."""
    try:
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        return {"git_commit": revision, "tracked_worktree_dirty": bool(dirty)}
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "tracked_worktree_dirty": None}


def generate_pool(args) -> None:
    """
    Run the collection-level retrieval workflow once in a new directory, saving rankings
    and the deduplicated pool. Export blank human judgment rows only with a valid frozen
    training record.
    """
    if args.run_dir.exists():
        raise ValueError("Run directory already exists; choose a new directory to preserve previous rankings and judgments")
    queries, training = read_json(args.queries), read_json(args.training_queries)
    validate_query_sets(queries, training)
    tuning_record = read_json(args.tuning_record) if args.tuning_record else None
    if args.tuning_record is not None:
        validate_tuning_record(tuning_record, training, ranking_parameters())
    load_dotenv(ROOT / ".env")
    with Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"), request_timeout=30, max_retries=0) as client:
        index = _index_metadata(client)
        metadata = {"index": index, **_revision(), "python_version": sys.version.split()[0],
                    "gazetteer": read_json(GAZETTEER_INFO) if GAZETTEER_INFO.is_file() else None,
                    "query_selection": "Fixed list chosen before retrieval; no random seed or performance-based selection"}
        run = create_run(queries, training, metadata, tuning_record,
                         search_fn=lambda query, variant, limit: ranking.search(query, variant, limit, client=client))
        if _index_metadata(client) != index:
            raise RuntimeError("Index changed during retrieval; rerun on a stable index")
    pool = validate_run(run)
    rows = judgment_rows(run, pool, parse_reuters(RAW_DIR)) if tuning_record is not None else None
    args.run_dir.mkdir(parents=True, exist_ok=False)
    write_json(args.run_dir / "rankings.json", run)
    write_json(args.run_dir / "pool.json", pool)
    if rows is not None:
        write_judgments(args.run_dir / "judgments.csv", rows)
        print(f"Saved {len(pool)} pooled query/article pairs and blank judgments in {args.run_dir}")
    else:
        print(f"Saved experimental preview of {len(pool)} query/article pairs in {args.run_dir}. Regenerate after tuning before judging.")


def score_pool(args) -> None:
    """
    Read a frozen run, validate its saved pool, import completed human labels and write
    the metric report without rerunning search.
    """
    run = read_json(args.run_dir / "rankings.json")
    pool = validate_run(run)
    if read_json(args.run_dir / "pool.json") != pool:
        raise ValueError("Saved pool does not match the variant-specific top-20 rankings")
    if run["tuning_record"] is None:
        raise ValueError("Experimental preview: regenerate the pool with a valid tuning record before judging")
    judgments = load_judgments(args.judgments or [args.run_dir / "judgments.csv"], pool, run["run_id"])
    report = evaluate_run(run, judgments)
    write_json(args.run_dir / "report.json", report)
    print("Variant  Precision@10  MAP@100  nDCG@10")
    for variant, metrics in report["variants"].items():
        print(f"{variant:>7}  {metrics['precision_at_10']:>12.4f}  {metrics['map_at_100']:>7.4f}  {metrics['ndcg_at_10']:>7.4f}")
    print(f"Saved {args.run_dir / 'report.json'}")


def main() -> int:
    """
    Dispatch the pool or score command and report validation, backend or file errors
    with a failing exit code.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pool = commands.add_parser("pool", help="Retrieve top 100, pool top 20, and prepare human judgments")
    pool.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    pool.add_argument("--queries", type=Path, default=QUERY_FILE)
    pool.add_argument("--training-queries", type=Path, default=TRAINING_FILE)
    pool.add_argument("--tuning-record", type=Path, help="Measured training selection; omit for an experimental preview")
    score = commands.add_parser("score", help="Score a frozen run using complete, manually judged pools")
    score.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    score.add_argument("--judgments", type=Path, nargs="+", help="One or more non-overlapping, adjudicated CSV files")
    args = parser.parse_args()
    try:
        (generate_pool if args.command == "pool" else score_pool)(args)
    except (ApiError, TransportError, ValueError, RuntimeError, OSError, KeyError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
