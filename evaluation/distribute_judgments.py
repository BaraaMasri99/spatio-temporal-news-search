"""Split the blank SCRUMIR-23 judgments.csv from a frozen evaluation run."""

import argparse
import csv
from pathlib import Path

from evaluation import retrieval_eval as ev

RUN_ROOT = ev.ROOT / "data/processed/retrieval_eval"
TUNING_RECORD = ev.ROOT / "evaluation/tuning_record.json"
JUDGES = ("Ali", "Baraa", "Basel")


def validated_rows(directory: Path) -> list[dict]:
    """
    Check that the evaluation run is frozen, reconstruct its pool and original variant-
    blind CSV, and reject changes to any original blank row.
    """
    run = ev.read_json(directory / "rankings.json")
    if not run.get("tuning_record"):
        raise ValueError("Expected a frozen evaluation run, not training or a preview")
    pool = ev.validate_run(run)
    if not pool or pool != ev.read_json(directory / "pool.json"):
        raise ValueError("Empty or mismatched evaluation pool")
    if (run["queries"] != ev.read_json(ev.QUERY_FILE)
            or run["training_queries"] != ev.read_json(ev.TRAINING_FILE)
            or run["parameters"] != ev.ranking_parameters()
            or run["tuning_record"] != ev.read_json(TUNING_RECORD)):
        raise ValueError("Run does not match the current query sets and frozen parameters")

    # The fingerprint covers rankings, but article content comes from the raw corpus.
    expected = ev.judgment_rows(run, pool, ev.parse_reuters(ev.RAW_DIR))
    with (directory / "judgments.csv").open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != ev.JUDGMENT_COLUMNS:
            raise ValueError("Expected the original blind judgment CSV header")
        rows = list(reader)
    if rows != expected:
        raise ValueError("Use the unchanged blank CSV with all original rows, fields and run IDs")
    return rows


def distribute(directory: Path) -> dict[str, int]:
    """
    Create assignment files only in a fresh directory beneath the evaluation-run
    directory. Round-robin the validated rows among the three judges and return their
    counts.
    """
    directory = directory.resolve()
    if RUN_ROOT.resolve() not in directory.parents:
        raise ValueError(f"Choose an evaluation run under {RUN_ROOT}")
    output = directory / "assignments"
    if output.exists():
        raise FileExistsError(f"Preserving existing assignments in {output}")
    rows = validated_rows(directory)
    output.mkdir(exist_ok=False)
    counts = {}
    # The harness orders by query and numeric article ID. Rotate continuously
    # to balance both each query and the overall workload to within one row.
    for offset, judge in enumerate(JUDGES):
        assigned = rows[offset::len(JUDGES)]
        ev.write_judgments(output / f"{judge}.csv", assigned)
        counts[judge] = len(assigned)
    return counts


def main():
    """Parse the evaluation run directory, distribute its blank rows and report the created assignments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True,
                        help="Directory containing rankings.json, pool.json and judgments.csv")
    args = parser.parse_args()
    try:
        counts = distribute(args.run_dir)
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        parser.error(str(exc))
    for name, count in counts.items():
        print(f"{args.run_dir / 'assignments' / (name + '.csv')}  {count} pairs")


if __name__ == "__main__":
    main()
