"""Hand-calculated metrics and a synthetic end-to-end evaluation workflow."""

import copy
import csv
from contextlib import redirect_stdout
from io import StringIO
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dotenv import load_dotenv
from elasticsearch import ConnectionError, Elasticsearch

from evaluation import retrieval_eval as ev
from evaluation.retrieval_metrics import (
    average_precision_at_100, mean_average_precision_at_100, ndcg_at_10, precision_at_10,
)
from src.extraction.geocoder import GAZETTEER
from src.retrieval import ranking
from src.retrieval.query_analyzer import analyze_query


def fake_search(query, variant, limit, **kwargs):
    """Synthetic rankings overlap, including documents unique to each variant."""
    if not query["text"] and variant in "AB":
        return {"total": 0, "results": [], "warnings": ["no usable text"]}
    first = 1 + 10 * ev.VARIANTS.index(variant)
    return {"total": 100, "warnings": [], "results": [
        {"id": str(i), "title": f"Article {i}", "date": "1987-06-15T00:00:00",
         "snippet": f"Snippet {i}", "score": 1 - (i - first) / 100, "geopoint": None}
        for i in range(first, first + limit)
    ]}


def fake_articles():
    # Test-only data, never exported into the real evaluation directories.
    """Yield synthetic source articles matching the fake ranking metadata."""
    for i in range(1, 131):
        yield {"id": str(i), "title": f"Article {i}", "date": "1987-06-15T00:00:00",
               "content": f"Article {i} full text,\nsecond line.", "dateline": "Example"}


def fixture_queries():
    """Load the fixed evaluation and training tuples used by harness tests."""
    return ev.read_json(ev.QUERY_FILE), ev.read_json(ev.TRAINING_FILE)


def fake_tuning_record(training):
    """Create synthetic tuning evidence matching the actual ranking configuration for tests."""
    parameters = ev.ranking_parameters()
    return {"training_queries": training,
            "selected_parameters": {key: parameters[key] for key in ("weights", "temporal_scale_days", "spatial_scale_km")},
            "training_mean_ndcg_at_10": .5, "evidence": "Synthetic unit test only"}


class MetricTests(unittest.TestCase):
    """Check grading formulas, cutoffs, duplicate rejection and empty lists by hand."""
    def test_hand_calculated_metrics(self):
        ranks = ["1", "2", "3", "4"]
        grades = {"1": 1, "2": 0, "3": 2, "5": 2}
        self.assertEqual(precision_at_10(ranks, grades), .2)
        self.assertAlmostEqual(average_precision_at_100(ranks, grades), (1 + 2 / 3) / 3)
        expected = (1 + 3 / math.log2(4)) / (3 + 3 / math.log2(3) + 1 / math.log2(4))
        self.assertAlmostEqual(ndcg_at_10(ranks, grades), expected)

    def test_unjudged_and_short_lists(self):
        grades = {"2": 2, "3": 1}
        self.assertEqual(precision_at_10(["1", "2"], grades), .1)
        self.assertEqual(average_precision_at_100(["1", "2"], grades), .25)
        self.assertAlmostEqual(ndcg_at_10(["1", "2"], grades), (3 / math.log2(3)) / (3 + 1 / math.log2(3)))
        self.assertGreater(ndcg_at_10(["2", "3"], grades), ndcg_at_10(["3", "2"], grades))

    def test_empty_results_and_no_relevant_documents(self):
        for metric in (precision_at_10, average_precision_at_100, ndcg_at_10):
            self.assertEqual(metric([], {"1": 2}), 0)
            self.assertEqual(metric(["1", "2"], {"1": 0}), 0)
            self.assertEqual(metric(["1"], {}), 0)

    def test_rank_10_and_rank_100_cutoffs(self):
        ranks = [str(i) for i in range(1, 102)]
        grades = {"10": 1, "100": 2, "101": 2}
        self.assertEqual(precision_at_10(ranks, grades), .1)
        self.assertAlmostEqual(average_precision_at_100(ranks, grades), (1 / 10 + 2 / 100) / 3)
        self.assertAlmostEqual(ndcg_at_10(ranks, grades), (1 / math.log2(11)) / (3 + 3 / math.log2(3) + 1 / math.log2(4)))

    def test_map_includes_every_query(self):
        rankings = {"Q1": ["1"], "Q2": [], "Q3": ["3"]}
        grades = {"Q1": {"1": 1}, "Q2": {"2": 2}, "Q3": {}}
        self.assertAlmostEqual(mean_average_precision_at_100(rankings, grades), 1 / 3)
        with self.assertRaises(ValueError):
            mean_average_precision_at_100(rankings, {"Q1": grades["Q1"]})

    def test_duplicate_ranks_and_invalid_grades_are_rejected(self):
        for metric in (precision_at_10, average_precision_at_100, ndcg_at_10):
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                metric(["1", "1"], {"1": 2})
            for grade in (-1, 3, 1.0, True, "2", None):
                with self.subTest(metric=metric.__name__, grade=grade):
                    with self.assertRaisesRegex(ValueError, "grades"):
                        metric(["1"], {"1": grade})


class QueryAndPoolTests(unittest.TestCase):
    """Check query separation, independent rankings, deduplication and run integrity."""
    def test_query_sets_and_separation(self):
        queries, training = fixture_queries()
        ev.validate_query_sets(queries, training)
        self.assertEqual(len(queries), 15)
        self.assertEqual([tuple(ev.query_tuple(q).values()) for q in queries[:5]], list(ev.MANDATORY))
        changed = copy.deepcopy(queries)
        changed[0]["text"] = "different"
        with self.assertRaisesRegex(ValueError, "mandatory"):
            ev.validate_query_sets(changed, training)
        overlapping = copy.deepcopy(training)
        overlapping[0].update(text="  COCOA HARVEST ", time="February  1987", place="brazil")
        with self.assertRaisesRegex(ValueError, "disjoint"):
            ev.validate_query_sets(queries, overlapping)
        with self.assertRaisesRegex(ValueError, "Exactly 15"):
            ev.validate_query_sets(queries[:-1], training)

    @unittest.skipUnless(GAZETTEER.is_file(), "GeoNames cache required")
    def test_all_planned_queries_normalize_with_real_extractors(self):
        queries, training = fixture_queries()
        for query in queries + training:
            with self.subTest(query=query["id"]):
                analyzed = analyze_query(ev.query_tuple(query))
                self.assertEqual(analyzed["warnings"], [])
                if query["time"]:
                    self.assertIsNotNone(analyzed["time_range"])
                if query["place"]:
                    self.assertIsNotNone(analyzed["place_location"])

    def test_independent_retrieval_and_top_twenty_pool(self):
        queries, _ = fixture_queries()
        search = Mock(side_effect=fake_search)
        rankings = ev.retrieve_rankings(queries, search)
        self.assertEqual(search.call_count, 60)
        self.assertEqual([call.args for call in search.call_args_list], [(ev.query_tuple(q), v, 100) for q in queries for v in ev.VARIANTS])
        pool = ev.build_pool(queries, rankings)
        q1 = {p["article_id"]: p for p in pool if p["query_id"] == "Q1"}
        self.assertEqual(len(q1), 50)
        self.assertEqual(q1["11"]["retrieved_by"], {"A": 11, "B": 1})
        self.assertEqual(q1["21"]["retrieved_by"], {"B": 11, "C": 1})
        self.assertNotIn("51", q1)
        self.assertEqual(len(rankings["Q1"]["A"]["results"]), 100)
        self.assertEqual(rankings["Q5"]["A"]["results"], [])
        self.assertEqual(rankings["Q5"]["B"]["results"], [])
        self.assertTrue(all(set(p["retrieved_by"]) <= {"C", "D"} for p in pool if p["query_id"] == "Q5"))
        self.assertEqual(pool, ev.build_pool(queries, ev.retrieve_rankings(queries, fake_search)))

    def test_corrupt_rankings_and_q5_are_rejected(self):
        queries, _ = fixture_queries()
        rankings = ev.retrieve_rankings(queries, fake_search)
        invalid = copy.deepcopy(rankings)
        invalid["Q1"]["A"]["results"][1] = invalid["Q1"]["A"]["results"][0]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            ev.build_pool(queries, invalid)
        invalid = copy.deepcopy(rankings)
        invalid["Q1"]["A"]["results"].pop()
        with self.assertRaisesRegex(ValueError, "complete top 100"):
            ev.build_pool(queries, invalid)
        invalid = copy.deepcopy(rankings)
        invalid["Q5"]["A"] = invalid["Q5"]["C"]
        with self.assertRaisesRegex(ValueError, "no results"):
            ev.build_pool(queries, invalid)

    def test_frozen_parameters_and_run_integrity(self):
        queries, training = fixture_queries()
        record = fake_tuning_record(training)
        run = ev.create_run(queries, training, {}, record, fake_search)
        self.assertEqual(run, ev.create_run(queries, training, {}, record, fake_search))
        altered = copy.deepcopy(run)
        altered["rankings"]["Q1"]["A"]["results"].reverse()
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            ev.validate_run(altered)
        altered = copy.deepcopy(record)
        altered["selected_parameters"]["temporal_scale_days"] = 3
        with self.assertRaisesRegex(ValueError, "parameters"):
            ev.create_run(queries, training, {}, altered, fake_search)
        altered = copy.deepcopy(record)
        altered["training_queries"] = queries
        with self.assertRaisesRegex(ValueError, "training tuples"):
            ev.create_run(queries, training, {}, altered, fake_search)


class JudgmentAndReportTests(unittest.TestCase):
    """Check blind judgments, complete grades and consistent scored reports."""
    @classmethod
    def setUpClass(cls):
        queries, training = fixture_queries()
        cls.snapshot = ev.create_run(queries, training, {}, fake_tuning_record(training), fake_search)
        cls.pool = ev.validate_run(cls.snapshot)
        cls.rows = ev.judgment_rows(cls.snapshot, cls.pool, fake_articles())

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def _completed_rows(self):
        return [{**row, "grade": "2" if row["article_id"] == "21" else "0", "annotator": "Synthetic test"} for row in self.rows]

    def test_blank_template_and_full_source_text(self):
        self.assertTrue(all(row["grade"] == "" and row["annotator"] == "" for row in self.rows))
        first = self.rows[0]
        self.assertEqual(first["query_id"], "Q1")
        self.assertEqual(first["content"], "Article 1 full text,\nsecond line.")
        self.assertNotIn("retrieved_by", first)
        self.assertEqual(set(first), set(ev.JUDGMENT_COLUMNS))
        file = self.directory / "blank.csv"
        ev.write_judgments(file, self.rows)
        with self.assertRaisesRegex(ValueError, "Incomplete judgments"):
            ev.load_judgments([file], self.pool, self.snapshot["run_id"])
        with self.assertRaises(FileExistsError):
            ev.write_judgments(file, self.rows)

    def test_load_split_completed_judgments_and_score(self):
        rows = self._completed_rows()
        split = len(rows) // 2
        files = [self.directory / "part1.csv", self.directory / "part2.csv"]
        ev.write_judgments(files[0], rows[:split])
        ev.write_judgments(files[1], rows[split:])
        judgments = ev.load_judgments(files, self.pool, self.snapshot["run_id"])
        self.assertEqual(judgments["Q1"]["21"], 2)
        self.assertEqual(judgments["Q1"]["1"], 0)
        report = ev.evaluate_run(self.snapshot, judgments)
        self.assertEqual(report["judged_pairs"], len(self.pool))
        self.assertEqual(set(report["variants"]), set(ev.VARIANTS))
        self.assertEqual(set(report["Q1_Q5_top_10"]), {f"Q{i}" for i in range(1, 6)})
        for variant in "AB":
            q5 = report["variants"][variant]["per_query"]["Q5"]
            self.assertEqual((q5["precision_at_10"], q5["ap_at_100"], q5["ndcg_at_10"]), (0, 0, 0))
        a = report["variants"]["A"]["per_query"]["Q1"]
        self.assertAlmostEqual(a["ap_at_100"], 1 / 21)
        self.assertEqual(a["unjudged_at_100"], 50)
        self.assertEqual(report["variants"]["C"]["per_query"]["Q1"]["precision_at_10"], .1)
        self.assertAlmostEqual(report["variants"]["A"]["map_at_100"], sum(q["ap_at_100"] for q in report["variants"]["A"]["per_query"].values()) / 15)
        self.assertEqual(report, ev.evaluate_run(self.snapshot, judgments))

    def test_incomplete_invalid_duplicate_and_wrong_run_judgments(self):
        rows = self._completed_rows()
        cases = [
            (rows[:-1], "Incomplete"),
            ([{**rows[0], "grade": ""}, *rows[1:]], "Incomplete"),
            ([{**rows[0], "grade": "3"}, *rows[1:]], "Invalid grade"),
            ([*rows, {**rows[0], "grade": "1"}], "duplicate"),
            ([{**rows[0], "run_id": "wrong"}, *rows[1:]], "another run"),
            ([{**rows[0], "article_id": "999999"}, *rows[1:]], "Unknown"),
        ]
        for i, (bad_rows, message) in enumerate(cases):
            file = self.directory / f"bad{i}.csv"
            ev.write_judgments(file, bad_rows)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                ev.load_judgments([file], self.pool, self.snapshot["run_id"])

    def test_incomplete_and_experimental_reports_refused(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            ev.evaluate_run(self.snapshot, {})
        queries, training = fixture_queries()
        preview = ev.create_run(queries, training, {}, None, fake_search)
        judgments = {}
        for item in self.pool:
            judgments.setdefault(item["query_id"], {})[item["article_id"]] = 0
        with self.assertRaisesRegex(ValueError, "Experimental preview"):
            ev.evaluate_run(preview, judgments)

    def test_score_pipeline_exports_report_only_after_complete_labels(self):
        ev.write_json(self.directory / "rankings.json", self.snapshot)
        ev.write_json(self.directory / "pool.json", self.pool)
        file = self.directory / "judgments.csv"
        ev.write_judgments(file, self.rows)
        report = self.directory / "report.json"
        args = SimpleNamespace(run_dir=self.directory, judgments=None)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            ev.score_pool(args)
        self.assertFalse(report.exists())
        completed = self.directory / "completed.csv"
        ev.write_judgments(completed, self._completed_rows())
        args.judgments = [completed]
        with redirect_stdout(StringIO()):
            ev.score_pool(args)
        self.assertEqual(ev.read_json(report)["run_id"], self.snapshot["run_id"])
        self.assertEqual(ev.read_json(report)["judged_pairs"], len(self.pool))


class PoolCommandTests(unittest.TestCase):
    """Check preview/frozen exports and absence of partial output on failure."""
    @patch.object(ev, "Elasticsearch")
    @patch.object(ev, "parse_reuters", side_effect=lambda _: fake_articles())
    @patch.object(ranking, "search", side_effect=fake_search)
    def test_frozen_and_preview_pool_exports(self, search, parser, elastic):
        client = elastic.return_value.__enter__.return_value
        client.info.return_value = {"version": {"number": "8.19.26"}}
        client.count.return_value = {"count": 21578}
        client.indices.get_settings.return_value = {"reuters21578": {"settings": {"index": {"uuid": "synthetic-index"}}}}
        _, training = fixture_queries()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            record = root / "tuning.json"
            ev.write_json(record, fake_tuning_record(training))
            for name, tuning in (("preview", None), ("frozen", record)):
                run_dir = root / name
                args = SimpleNamespace(run_dir=run_dir, queries=ev.QUERY_FILE, training_queries=ev.TRAINING_FILE, tuning_record=tuning)
                with redirect_stdout(StringIO()):
                    ev.generate_pool(args)
                run = ev.read_json(run_dir / "rankings.json")
                self.assertEqual(ev.read_json(run_dir / "pool.json"), ev.validate_run(run))
                self.assertEqual((run_dir / "judgments.csv").exists(), tuning is not None)
                with self.assertRaisesRegex(ValueError, "already exists"):
                    ev.generate_pool(args)
            self.assertEqual(search.call_count, 120)
            parser.assert_called_once()
            with (root / "frozen/judgments.csv").open(encoding="utf-8-sig", newline="") as source:
                rows = list(csv.DictReader(source))
            self.assertEqual(len(rows), len(ev.read_json(root / "frozen/pool.json")))
            self.assertTrue(all(row["grade"] == "" for row in rows))

    @patch.object(ev, "Elasticsearch")
    def test_unavailable_backend_leaves_no_partial_run(self, elastic):
        elastic.return_value.__enter__.return_value.info.side_effect = ConnectionError("offline")
        with TemporaryDirectory() as temporary:
            args = SimpleNamespace(run_dir=Path(temporary) / "run", queries=ev.QUERY_FILE,
                                   training_queries=ev.TRAINING_FILE, tuning_record=None)
            with self.assertRaises(ConnectionError):
                ev.generate_pool(args)
            self.assertFalse(args.run_dir.exists())


@unittest.skipUnless(os.getenv("IR_TEST_REAL_EVAL") == "1", "live Reuters evaluation retrieval is opt-in")
class LiveEvaluationTests(unittest.TestCase):
    """Exercise real retrieval and pooling for course examples."""
    def test_q1_q5_real_rankings_and_pool(self):
        queries, _ = fixture_queries()
        subset = [queries[0], queries[4]]
        load_dotenv(ev.ROOT / ".env")
        with Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"), request_timeout=30, max_retries=0) as client:
            ev._index_metadata(client)
            ranks = ev.retrieve_rankings(subset, lambda q, v, limit: ranking.search(q, v, limit, client=client))
            pool = ev.build_pool(subset, ranks)
            self.assertEqual(ranks["Q5"]["A"]["results"], [])
            self.assertEqual(ranks["Q5"]["B"]["results"], [])
            self.assertTrue(ranks["Q5"]["C"]["results"])
            self.assertTrue(ranks["Q5"]["D"]["results"])
            self.assertTrue(pool)
            self.assertEqual(len(pool), len({(p["query_id"], p["article_id"]) for p in pool}))
