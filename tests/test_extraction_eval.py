"""Checks for the SCRUMIR-22 evaluation formulas on small hand-worked examples."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluation import extraction_eval

from evaluation.extraction_eval import (annotator_data, match_expressions, predicted_countries, reuters_code, sample_place_ids,
                                        sample_time_ids, set_metrics, temporal_metrics, validate_annotations)


def expr(text, value, start, end=None):
    """Build a small temporal expression for hand-calculated evaluation fixtures."""
    return {"text": text, "value": value, "start": start, "end": end or start}


class CountryMetrics(unittest.TestCase):
    """Check country-code mapping, dateline comparisons and micro/macro metrics."""
    def test_hand_worked_example(self):
        # gold {a,b} pred {a,c}; gold {a} pred {}; gold {b} pred {b}
        # tp a,b = 2; fp c = 1; fn b,a = 2
        m = set_metrics([({"a", "b"}, {"a", "c"}), ({"a"}, set()), ({"b"}, {"b"})])
        self.assertEqual((m["tp"], m["fp"], m["fn"]), (2, 1, 2))
        self.assertEqual(m["micro"], {"precision": 0.6667, "recall": 0.5, "f1": 0.5714})
        # a and b: P 1, R 0.5, F1 0.6667; c: never in gold, all 0
        self.assertEqual(m["macro"], {"precision": 0.6667, "recall": 0.3333, "f1": 0.4444})
        self.assertEqual(m["articles_without_prediction"], 1)
        self.assertEqual(m["labels"], 3)

    def test_nothing_predicted_scores_zero(self):
        m = set_metrics([({"usa"}, set())])
        self.assertEqual(m["micro"], {"precision": 0.0, "recall": 0.0, "f1": 0.0})

    def test_reuters_codes(self):
        self.assertEqual(reuters_code("united states"), "usa")
        self.assertEqual(reuters_code("soviet union"), "ussr")
        self.assertEqual(reuters_code("west germany"), "west-germany")
        self.assertEqual(reuters_code("brazil"), "brazil")

    def test_dateline_and_null_countries(self):
        row = {"dateline_country": "united kingdom",
               "georeferences": [{"text": "Bahia", "country": "brazil"}, {"text": "Atlantic", "country": None}]}
        self.assertEqual(predicted_countries(row), {"uk", "brazil"})
        self.assertEqual(predicted_countries(row, use_dateline=False), {"brazil"})


class Sampling(unittest.TestCase):
    """Verify deterministic eligible sampling and the separate handout article."""
    def test_seeded_and_only_labelled_articles(self):
        articles = [{"id": str(i), "places": ["usa"] if i % 2 else []} for i in range(1, 2001)]
        ids = sample_place_ids(articles, size=500)
        self.assertEqual(ids, sample_place_ids(articles, size=500))
        self.assertEqual(len(set(ids)), 500)
        self.assertTrue(all(int(i) % 2 for i in ids))
        self.assertEqual(ids, sorted(ids, key=int))

    def test_time_sample_leaves_out_handout_and_empty_articles(self):
        articles = [{"id": str(i), "title": "" if i == 3 else "T", "content": ""} for i in range(1, 60)]
        ids = sample_time_ids(articles, size=50)
        self.assertNotIn("1", ids)
        self.assertNotIn("3", ids)
        self.assertEqual(len(ids), 50)


class TemporalMetrics(unittest.TestCase):
    """Check exact and overlap matching, normalization and metrics."""
    def test_matching_exact_before_overlap(self):
        gold = [expr("February 22", "1987-02-22", "1987-02-22")]
        pred = [expr("the week ended February 22", "1987-02-16", "1987-02-16", "1987-02-22"),
                expr("February 22", "1987-02-22", "1987-02-22")]
        pairs, missed, spurious = match_expressions(gold, pred)
        self.assertEqual([(p["text"], exact) for _, p, exact in pairs], [("February 22", True)])
        self.assertEqual((missed, len(spurious)), ([], 1))

    def test_hand_worked_example(self):
        gold = [expr("last year", "1986", "1986-01-01", "1986-12-31"),
                expr("February 22", "1987-02-22", "1987-02-22"),
                expr("March", "1987-03", "1987-03-01", "1987-03-31")]
        pred = [expr("Last  year", "1986", "1986-01-01", "1986-12-31"),
                expr("week ended February 22", "1987-02-16", "1987-02-16", "1987-02-22"),
                expr("1985", "1985", "1985-01-01", "1985-12-31")]
        m = temporal_metrics([(gold, pred)])
        # 'last year' matches exactly, 'February 22' only by overlap with wrong
        # bounds, 'March' is missed and '1985' is spurious.
        self.assertEqual(m["detection_strict"], {"precision": 0.3333, "recall": 0.3333, "f1": 0.3333})
        self.assertEqual(m["detection_lenient"], {"precision": 0.6667, "recall": 0.6667, "f1": 0.6667})
        self.assertEqual(m["normalisation_bounds_accuracy"], 0.5)
        self.assertEqual(m["normalisation_value_accuracy"], 0.5)
        self.assertEqual(m["correct"], {"precision": 0.3333, "recall": 0.3333, "f1": 0.3333})

    def test_articles_without_expressions(self):
        m = temporal_metrics([([], [])])
        self.assertEqual(m["correct"], {"precision": 0.0, "recall": 0.0, "f1": 0.0})


class Validation(unittest.TestCase):
    """Detect malformed or incomplete temporal annotations before scoring."""
    article = {"9": {"id": "9", "date": "1987-02-26T15:01:01", "title": "COCOA",
                     "content": "Arrivals for the week ended February 22 rose."}}

    def entry(self, *expressions, reviewed=True):
        return [{"id": "9", "date": self.article["9"]["date"], "annotator": "Test",
                 "required_check": False, "reviewed": reviewed, "expressions": list(expressions)}]

    def test_good_annotation(self):
        good = expr("the week ended February 22", "1987-02-16", "1987-02-16", "1987-02-22")
        self.assertEqual(validate_annotations(self.entry(good), self.article), [])

    def test_problems_are_reported(self):
        problems = validate_annotations(self.entry(
            expr("the week ending Feb 22", "1987-02-16", "1987-02-16", "1987-02-22"),
            expr("February 22", "22/02/1987", "1987-02-22"),
            expr("week", "1987-02", "1987-02-28", "1987-02-01"),
            {"text": "February 22"}, reviewed=False), self.article)
        self.assertEqual(len(problems), 5)
        self.assertIn("not marked reviewed", problems[0])

    def test_reviewed_empty_article_is_valid(self):
        self.assertEqual(validate_annotations(self.entry(), self.article), [])

    def test_invalid_identity_and_fields(self):
        entry = self.entry(expr("", "1987-02-30", "1987-02-30"),
                           expr("February 22", "1987-99", "19870222"))
        entry[0].update(date="1987-01-01T00:00:00", annotator="")
        problems = validate_annotations(entry, self.article)
        self.assertEqual(len(problems), 7)
        self.assertTrue(any("publication date" in p for p in problems))
        self.assertTrue(any("missing annotator" in p for p in problems))

    def test_scoring_requires_complete_sample_and_separate_handout(self):
        sample = self.entry()[0]
        handout = {**sample, "id": "1", "required_check": True}
        articles = [self.article["9"], {**self.article["9"], "id": "1"}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "temporal_annotations.json"
            with patch.object(extraction_eval, "OUT_DIR", Path(directory)), \
                 patch.object(extraction_eval, "_articles", return_value=articles), \
                 patch.object(extraction_eval, "sample_time_ids", return_value=["9"]):
                for seed, entries in ((43, [sample]), (43, [sample, handout, handout]),
                                      (43, [sample, {**handout, "required_check": False}]),
                                      (44, [sample, handout])):
                    with self.subTest(seed=seed, entries=entries):
                        path.write_text(json.dumps({"seed": seed, "articles": entries}), encoding="utf-8")
                        with self.assertRaisesRegex(SystemExit, "separate handout"):
                            extraction_eval.time_score()


class AnnotatorData(unittest.TestCase):
    """Check that the blinded annotation page contains the intended source fields."""
    def test_text_only_and_handout_last(self):
        articles = {i: {"id": i, "date": "1987-02-26T15:01:01", "dateline": "", "title": "T", "content": "C",
                        "places": ["usa"], "temporal_expressions": ["not shown"]} for i in ("1", "5", "9")}
        data = annotator_data(articles, ["5", "9"])
        self.assertEqual([a["id"] for a in data["articles"]], ["5", "9", "1"])
        self.assertEqual([a["required_check"] for a in data["articles"]], [False, False, True])
        self.assertEqual(set(data["articles"][0]),
                         {"id", "date", "dateline", "title", "content", "required_check"})


if __name__ == "__main__":
    unittest.main()
