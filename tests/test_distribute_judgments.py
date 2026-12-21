"""Synthetic evaluation runs in temporary directories only. No live retrieval."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from evaluation import distribute_judgments as split
from evaluation import retrieval_eval as ev
from tests.test_retrieval_eval import fake_articles, fake_search, fake_tuning_record, fixture_queries


class DistributionTests(unittest.TestCase):
    """Check a complete blind assignment and protection against altered judgment files."""
    @classmethod
    def setUpClass(cls):
        queries, training = fixture_queries()
        cls.record = fake_tuning_record(training)
        cls.snapshot = ev.create_run(queries, training, {}, cls.record, fake_search)
        cls.pool = ev.validate_run(cls.snapshot)
        cls.rows = ev.judgment_rows(cls.snapshot, cls.pool, fake_articles())

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = root / "synthetic"
        self.directory.mkdir()
        self.output = self.directory / "assignments"
        self.enterContext(patch.object(split, "RUN_ROOT", root))
        self.enterContext(patch.object(split, "TUNING_RECORD", root / "record.json"))
        self.enterContext(patch.object(ev, "parse_reuters", side_effect=lambda _: fake_articles()))
        ev.write_json(split.TUNING_RECORD, self.record)
        ev.write_json(self.directory / "rankings.json", self.snapshot)
        ev.write_json(self.directory / "pool.json", self.pool)
        ev.write_judgments(self.directory / "judgments.csv", self.rows)

    def test_blind_exact_coverage_for_ali(self):
        counts = split.distribute(self.directory)
        self.assertEqual(counts, {"Ali": len(self.rows)})
        self.assertEqual([path.name for path in self.output.iterdir()], ["Ali.csv"])
        with (self.output / "Ali.csv").open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            self.assertEqual(tuple(reader.fieldnames), ev.JUDGMENT_COLUMNS)
            rows = list(reader)
        self.assertEqual(rows, self.rows)
        self.assertTrue(all(not row["grade"] for row in rows))
        self.assertEqual(len({(r["query_id"], r["article_id"]) for r in rows}), len(self.rows))

        # Synthetic fixture grades only: the scorer accepts a single complete final file.
        completed = self.directory / "final" / "Ali.csv"
        completed.parent.mkdir()
        ev.write_judgments(completed, [{**row, "grade": "1", "annotator": "Synthetic Ali"}
                                       for row in rows])
        ev.score_pool(SimpleNamespace(run_dir=self.directory, judgments=[completed]))
        report = ev.read_json(self.directory / "report.json")
        self.assertEqual(report["judged_pairs"], len(rows))

    def test_reject_csv_changes_before_writing(self):
        path = self.directory / "judgments.csv"
        for change in ({"run_id": "wrong"}, {"content": "altered"}, {"grade": "2"},
                       {"query_id": "T1"}, {"article_id": "99999"}):
            with self.subTest(change=change):
                path.unlink()
                ev.write_judgments(path, [{**self.rows[0], **change}, *self.rows[1:]])
                with self.assertRaises(ValueError):
                    split.distribute(self.directory)
        for rows in (self.rows[:-1], [self.rows[1], *self.rows[1:]]):
            path.unlink()
            ev.write_judgments(path, rows)
            with self.assertRaises(ValueError):
                split.distribute(self.directory)
        self.assertFalse(self.output.exists())

    def test_reject_preview_training_and_corrupt_fingerprint(self):
        preview = ev.create_run(*fixture_queries(), {}, None, fake_search)
        for run in (preview, {"grid": [], "queries": self.snapshot["training_queries"]},
                    dict(self.snapshot, run_id="tampered")):
            ev.write_json(self.directory / "rankings.json", run)
            with self.assertRaises(ValueError):
                split.distribute(self.directory)
        self.assertFalse(self.output.exists())

    def test_reject_changed_record_or_pool(self):
        ev.write_json(split.TUNING_RECORD, dict(self.record, evidence="other synthetic run"))
        with self.assertRaises(ValueError):
            split.distribute(self.directory)
        ev.write_json(split.TUNING_RECORD, self.record)
        ev.write_json(self.directory / "pool.json", self.pool[:-1])
        with self.assertRaises(ValueError):
            split.distribute(self.directory)
        self.assertFalse(self.output.exists())

    def test_never_overwrite(self):
        self.output.mkdir()
        completed = self.output / "Ali.csv"
        previous = self.output / "Baraa.csv"
        completed.write_text("synthetic completed work", encoding="utf-8")
        previous.write_text("synthetic historical work", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            split.distribute(self.directory)
        self.assertEqual(completed.read_text(encoding="utf-8"), "synthetic completed work")
        self.assertEqual(previous.read_text(encoding="utf-8"), "synthetic historical work")
        self.assertEqual(set(self.output.iterdir()), {completed, previous})
