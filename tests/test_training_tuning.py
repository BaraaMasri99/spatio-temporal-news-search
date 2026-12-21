"""All grades here are synthetic test fixtures, never project judgments."""

from pathlib import Path
import csv
import hashlib
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation import training_tuning as t


class TrainingTests(unittest.TestCase):
    """Verify the fixed grid, training separation, candidate reuse, restoration and synthetic grades."""
    def test_grid_order(self):
        actual = [(tuple(p["weights"][k] for k in ("bm25", "semantic", "temporal", "spatial")),
                   p["temporal_scale_days"], p["spatial_scale_km"]) for p in t.GRID]
        self.assertEqual(len(set(actual)), 36)
        self.assertEqual(actual, [(w, d, s) for w in ((.4, .3, .15, .15), (.5, .2, .15, .15),
                                                    (.3, .3, .2, .2), (.4, .2, .2, .2))
                                  for d in [7, 3, 14] for s in [500, 250, 1000]])

    def test_training_isolation(self):
        queries = t.training_queries()
        self.assertEqual([q["id"] for q in queries], ["T1", "T2", "T3", "T4"])
        for bad in (dict(queries[0], id="Q1"), dict(queries[0], text="other")):
            with patch.object(t.ev, "read_json", side_effect=[[bad, *queries[1:]], {"training_queries": queries}]):
                with self.assertRaises(ValueError):
                    t.training_queries()

    @patch.object(t, "analyze_query", return_value={"warnings": []})
    @patch.object(t.ranking, "collect_candidates", return_value=({}, None))
    def test_reuse_and_restoration(self, collect, analyze):
        before = t.ev.ranking_parameters()
        seen = []

        def capture(*args, **kwargs):
            seen.append((t.ranking.WEIGHTS, t.ranking.TEMPORAL_SCALE, t.ranking.SPATIAL_SCALE))
            return []

        with patch.object(t.ranking, "rank_candidates", side_effect=capture):
            result = t.rank_tuple(None, {})
        self.assertEqual([c.args[2] for c in collect.call_args_list], list("ABCD"))
        self.assertEqual(len(result["rankings"]), 39)
        self.assertEqual(seen[:4], [seen[0]] * 4)
        self.assertEqual(seen[-1], (t.GRID[-1]["weights"], 14, 1000))
        self.assertEqual(before, t.ev.ranking_parameters())
        with patch.object(t.ranking, "rank_candidates", side_effect=[[]] * 38 + [RuntimeError()]):
            with self.assertRaises(RuntimeError):
                t.rank_tuple(None, {})
        self.assertEqual(before, t.ev.ranking_parameters())

    def test_pair_pool_depth_and_deduplication(self):
        ranks = {"rankings": {"A": [[str(i), 0] for i in range(1, 22)], "D01": [["1", 1]]}}
        pairs = t.pool_pairs({"T1": ranks, "T2": ranks})
        self.assertEqual(len(pairs), 40)
        self.assertIn(("T2", "1"), pairs)
        self.assertNotIn(("T1", "21"), pairs)

    def test_synthetic_ndcg_and_first_tie(self):
        results = {f"T{i}": {"rankings": {f"D{j:02}": [["1", 1], ["2", 0]] for j in range(1, 37)}}
                   for i in range(1, 5)}
        grades = {q: {"1": 2, "2": 0} for q in results}
        grades["T4"] = {"1": 0, "2": 0}
        results["T1"]["rankings"]["D01"].reverse()
        scores, best = t.measure(results, grades)
        self.assertEqual(len(scores), 36)
        self.assertLess(scores[0]["mean_ndcg_at_10"], .75)
        self.assertEqual(best["mean_ndcg_at_10"], .75)
        self.assertEqual(best["configuration"], "D02")

    def test_frozen_metadata(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        run = {"grid": t.GRID, "queries": t.training_queries(), "metadata": {"index": "fixture"},
               "results": {}, "pool_sha256": t.ev._fingerprint([])}
        run["run_id"] = t.ev._fingerprint(run)
        t.ev.write_json(folder / "pool.json", [])
        t.ev.write_json(folder / "rankings.json", run)
        self.assertEqual(t.load_run(folder)[0], run)
        run["metadata"]["index"] = "changed"
        t.ev.write_json(folder / "rankings.json", run)
        with self.assertRaises(ValueError):
            t.load_run(folder)

    def test_prepare_full_baraa_assignment(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        gazetteer = folder / "gazetteer.tsv"
        gazetteer.write_bytes(b"synthetic gazetteer")
        info = folder / "gazetteer_info.json"
        t.ev.write_json(info, {"gazetteer_sha256": hashlib.sha256(gazetteer.read_bytes()).hexdigest()})
        self.enterContext(patch.object(t.geocoder, "GAZETTEER", gazetteer))
        self.enterContext(patch.object(t.geocoder, "GAZETTEER_INFO", info))
        self.enterContext(patch.object(t, "load_dotenv"))
        self.enterContext(patch.dict(os.environ, {"ELASTICSEARCH_URL": "http://fixture"}))
        self.enterContext(patch.object(t, "Elasticsearch"))
        self.enterContext(patch.object(t.ev, "_index_metadata", return_value={"uuid": "synthetic"}))
        self.enterContext(patch.object(t.ev, "_revision", return_value={"git_commit": "synthetic"}))
        self.enterContext(patch.object(t, "rank_tuple", return_value={"rankings": {"A": [["1", 1.0]]}}))
        self.enterContext(patch.object(t, "fetch_pool", side_effect=lambda client, pairs: [
            {"query_id": qid, "article_id": aid, "id": aid, "title": "Synthetic", "date": "",
             "dateline": "", "content": "test"} for qid, aid in pairs
        ]))

        run_dir = folder / "run"
        t.prepare(run_dir)
        run, pool = t.load_run(run_dir)
        assignment = run_dir / "Baraa-all.csv"
        self.assertEqual(assignment.read_bytes(), (run_dir / "judgments.csv").read_bytes())
        self.assertEqual({path.name for path in run_dir.glob("*.csv")}, {"judgments.csv", "Baraa-all.csv"})
        with assignment.open(encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(rows, t.template(run, pool))
        self.assertEqual(len(rows), 4)
        with self.assertRaises(ValueError):
            t.import_grades([assignment], run, pool)
        completed = run_dir / "Baraa-final.csv"
        t.ev.write_judgments(completed, [{**row, "grade": "1", "annotator": "Synthetic Baraa"} for row in rows])
        self.assertEqual(t.import_grades([completed], run, pool), {f"T{i}": {"1": 1} for i in range(1, 5)})
        with self.assertRaises(ValueError):
            t.prepare(run_dir)
        self.assertEqual(assignment.read_bytes(), (run_dir / "judgments.csv").read_bytes())

    def test_synthetic_judgment_validation(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        run = {"queries": t.training_queries(), "run_id": "synthetic"}
        pool = [dict(query_id="T1", article_id=i, id=i, title=i, date="", dateline="", content="test")
                for i in ("1", "2")]
        rows = t.template(run, pool)
        self.assertTrue(all(not r["grade"] for r in rows))
        self.assertFalse({"rank", "score", "variant", "configuration"} & rows[0].keys())
        a, b = [dict(r, grade="2", annotator="fixture") for r in rows]
        invalid = [[a], [a, a, b], [a, b, dict(b, article_id="3")]]
        for key, value in [("grade", ""), ("grade", "3"), ("grade", "1.0"), ("annotator", ""),
                           ("run_id", "wrong"), ("query_id", "Q1"), ("article_id", "3"),
                           ("title", "changed"), ("query_text", "changed")]:
            invalid.append([a, dict(b, **{key: value})])
        for i, bad in enumerate(invalid):
            path = folder / f"bad{i}.csv"
            t.ev.write_judgments(path, bad)
            with self.assertRaises(ValueError):
                t.import_grades([path], run, pool)
        paths = [folder / "a.csv", folder / "b.csv"]
        for path, row in zip(paths, (a, b)):
            t.ev.write_judgments(path, [row])
        self.assertEqual(t.import_grades(paths, run, pool), {"T1": {"1": 2, "2": 2}})

    def test_ai_assisted_score_preserves_methodology_and_original_reports(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        directory = root / "synthetic"
        directory.mkdir()
        queries = t.training_queries()
        pool = [{"query_id": q["id"], "article_id": "1", "id": "1", "title": "Synthetic",
                 "date": "", "dateline": "", "content": "Fixture"} for q in queries]
        run = {"grid": t.GRID, "queries": queries, "metadata": {"index": "synthetic"},
               "results": {q["id"]: {"rankings": {f"D{i:02}": [["1", 1.0]] for i in range(1, 37)}}
                           for q in queries}, "pool_sha256": t.ev._fingerprint(pool)}
        run["run_id"] = t.ev._fingerprint(run)
        t.ev.write_json(directory / "rankings.json", run)
        t.ev.write_json(directory / "pool.json", pool)
        completed = directory / "synthetic-assistance.csv"
        t.ev.write_judgments(completed, [{**row, "grade": "1", "annotator": "Synthetic AI proposal"}
                                        for row in t.template(run, pool)])
        method = {"method": "AI-assisted training evaluation", "approval": "Synthetic fixture approval",
                  "run_id": run["run_id"], "judgments_sha256": hashlib.sha256(completed.read_bytes()).hexdigest()}
        with patch.object(t.ev, "ROOT", root):
            with self.assertRaises(ValueError):
                t.score(directory, [completed], {**method, "judgments_sha256": "mismatch"})
            self.assertFalse((directory / "scores.json").exists())
            t.score(directory, [completed], method)
            for filename in ("scores.json", "proposed_tuning_record.json"):
                self.assertEqual(t.ev.read_json(directory / filename)["methodology"], method)
            with self.assertRaises(FileExistsError):
                t.score(directory, [completed], method)
