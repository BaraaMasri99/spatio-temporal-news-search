"""Tests for src.extraction.temporal (SCRUMIR-9).

Run from the repository root:  python -m unittest tests.test_temporal -v
"""

import json
import unittest
from pathlib import Path

from src.extraction.temporal import extract_article_temporal, extract_temporal, normalize_query_time

FIXTURES = Path("tests/fixtures")
REFERENCE = "1987-02-26T15:01:01"  # article 1, a Thursday


class TemporalTestCase(unittest.TestCase):
    """Share assertions for the temporal normalizer."""
    def check(self, cases, reference=REFERENCE):
        """Each case is (text, [(surface, value, start, end), ...])."""
        for text, expected in cases:
            with self.subTest(text):
                found = [(e["text"], e["value"], e["start"], e["end"]) for e in extract_temporal(text, reference)]
                self.assertEqual(found, expected)

    def check_range(self, cases, reference=REFERENCE):
        """Each case is (expression, start, end); the whole text must be matched."""
        self.check([(text, [(text, start, start, end)]) for text, start, end in cases], reference)


class ContractTests(TemporalTestCase):
    """Check the handout expressions, output shape and article entry point."""
    def test_handout_examples(self):
        self.check([
            ("February 22", [("February 22", "1987-02-22", "1987-02-22", "1987-02-22")]),
            ("early January", [("early January", "1987-01-05", "1987-01-01", "1987-01-10")]),
            ("last year", [("last year", "1986", "1986-01-01", "1986-12-31")]),
            ("the week ended February 22", [("the week ended February 22", "1987-02-16", "1987-02-16", "1987-02-22")]),
        ])

    def test_fixture_article(self):
        article = json.loads((FIXTURES / "article_parsed.json").read_text(encoding="utf-8"))
        enriched = json.loads((FIXTURES / "article_enriched.json").read_text(encoding="utf-8"))
        self.assertEqual(extract_article_temporal(article), enriched["temporal_expressions"])

    def test_title_and_body_are_both_searched(self):
        article = {"title": "TRADE GAP WIDENS IN JANUARY", "content": "It narrowed in 1986.", "date": REFERENCE}
        self.assertEqual([e["value"] for e in extract_article_temporal(article)], ["1987-01", "1986"])

    def test_no_expression(self):
        self.assertEqual(extract_temporal("", REFERENCE), [])
        self.assertEqual(extract_temporal("Cocoa prices rose.", REFERENCE), [])


class PointTests(TemporalTestCase):
    """Exercise calendar points and reference-date interpretation."""
    def test_dates(self):
        self.check_range([
            ("March 31, 1986", "1986-03-31", "1986-03-31"),
            ("15 June 1987", "1987-06-15", "1987-06-15"),
            ("Jan. 5", "1987-01-05", "1987-01-05"),
            ("May one", "1987-05-01", "1987-05-01"),
            ("Monday, March 2", "1987-03-02", "1987-03-02"),
            ("yesterday", "1987-02-25", "1987-02-25"),
            ("end-June", "1987-06-30", "1987-06-30"),
            ("year-end 1986", "1986-12-31", "1986-12-31"),
        ])

    def test_yearless_dates_take_the_closest_year(self):
        self.check([
            ("in December", [("December", "1986-12", "1986-12-01", "1986-12-31")]),
            ("in April", [("April", "1987-04", "1987-04-01", "1987-04-30")]),
            ("February last year", [("February last year", "1986-02", "1986-02-01", "1986-02-28")]),
            ("December and January 1987", [("December", "1986-12", "1986-12-01", "1986-12-31"),
                                           ("January 1987", "1987-01", "1987-01-01", "1987-01-31")]),
        ])
        self.check([("will go into force on October 1", [("October 1", "1987-10-01", "1987-10-01", "1987-10-01")])],
                   "1987-03-23")

    def test_weekdays(self):
        self.check([
            ("said on Tuesday", [("Tuesday", "1987-02-24", "1987-02-24", "1987-02-24")]),
            ("will meet on Monday", [("Monday", "1987-03-02", "1987-03-02", "1987-03-02")]),
            ("last Thursday", [("last Thursday", "1987-02-19", "1987-02-19", "1987-02-19")]),
            ("Tuesday next week", [("Tuesday next week", "1987-03-03", "1987-03-03", "1987-03-03")]),
        ])


class RangeTests(TemporalTestCase):
    """Exercise relative ranges and calendar-period prefix rules."""
    def test_period_ended(self):
        self.check_range([
            ("four weeks ended Feb 14", "1987-01-18", "1987-02-14"),
            ("nine months ended January 31, 1987", "1986-05-01", "1987-01-31"),
            ("year ended December 31", "1986-01-01", "1986-12-31"),
            ("year ending December 31", "1987-01-01", "1987-12-31"),
        ])

    def test_parts_of_a_period(self):
        self.check_range([
            ("the first quarter of 1987", "1987-01-01", "1987-03-31"),
            ("last year's fourth quarter", "1986-10-01", "1986-12-31"),
            ("first nine months of 1986", "1986-01-01", "1986-09-30"),
            ("last week of March 1987", "1987-03-25", "1987-03-31"),
            ("late last year", "1986-09-01", "1986-12-31"),
            ("early 1990s", "1990-01-01", "1992-12-31"),
            ("earlier this month", "1987-02-01", "1987-02-26"),
        ])

    def test_bare_quarter_prefers_the_past_unless_the_sentence_looks_ahead(self):
        self.check([
            ("growth in the third quarter", [("third quarter", "1986-07-01", "1986-07-01", "1986-09-30")]),
            ("it will open in the third quarter", [("third quarter", "1987-07-01", "1987-07-01", "1987-09-30")]),
        ])

    def test_relative_ranges(self):
        self.check_range([
            ("last week", "1987-02-16", "1987-02-22"),
            ("next two weeks", "1987-02-26", "1987-03-12"),
            ("April 6-10", "1987-04-06", "1987-04-10"),
            ("1986/87", "1986-01-01", "1987-12-31"),
        ])
        self.check([
            ("next month", [("next month", "1987-03", "1987-03-01", "1987-03-31")]),
            ("a year ago", [("a year ago", "1986", "1986-01-01", "1986-12-31")]),
        ])
        self.check_range([("first six months", "1987-01-01", "1987-06-30")], "1987-06-29")


class FalsePositiveTests(TemporalTestCase):
    """Check quantities and invalid dates are rejected."""
    def test_not_dates(self):
        for text in ("FED MAY BUY BILLS", "It May downgrade the debt", "DEC said sales rose", "sold 1950 tonnes",
                     "rose to 1987.5 points", "155,1986 bags", "USA Today", "in recent years"):
            with self.subTest(text):
                self.assertEqual(extract_temporal(text, REFERENCE), [])

    def test_quantity_after_month_is_not_a_day(self):
        for text in ("In March 12.5 mln", "In March 12 pct", "In March three ships"):
            with self.subTest(text):
                self.assertEqual([e["value"] for e in extract_temporal(text, REFERENCE)], ["1987-03"])

    def test_beginning_in_a_year_is_the_year(self):
        self.assertEqual([e["value"] for e in extract_temporal("beginning in 1998", REFERENCE)], ["1998"])
        self.assertEqual([e["text"] for e in extract_temporal("a faulty start this spring", REFERENCE)], ["this spring"])

    def test_impossible_date_is_omitted(self):
        self.assertEqual(extract_temporal("February 31, 1987", REFERENCE), [])

    def test_expressions_do_not_cross_lines(self):
        self.assertEqual([e["text"] for e in extract_temporal("PRICES RISE IN MARCH\n12 ships", REFERENCE)], ["MARCH"])


class QueryTests(unittest.TestCase):
    """Check query reference dates, mandatory examples and unresolved inputs."""
    def check(self, text, start, end, reference=None):
        with self.subTest(text):
            self.assertEqual(normalize_query_time(text, reference), {"start": start, "end": end})

    def test_required_queries(self):
        self.check("February 1987", "1987-02-01", "1987-02-28")             # Q1
        self.check("last week of March 1987", "1987-03-25", "1987-03-31")   # Q2
        self.check("April 1987", "1987-04-01", "1987-04-30")                # Q4
        self.check("15 June 1987", "1987-06-15", "1987-06-15")              # Q5

    def test_reference_date(self):
        self.check("last week", "1987-10-12", "1987-10-18")  # default 1987-10-20
        self.check("last week", "1987-02-16", "1987-02-22", "1987-02-26")

    def test_user_spelling_and_ranges(self):
        self.check("may", "1987-05-01", "1987-05-31")
        self.check("1987-06-15", "1987-06-15", "1987-06-15")
        self.check("march to june 1985", "1985-03-01", "1985-06-30")

    def test_year_before_month_is_one_month(self):
        self.check("1987 February", "1987-02-01", "1987-02-28", "1987-12-31")
        self.check("1988 Feb", "1988-02-01", "1988-02-29")

    def test_unresolved(self):
        for text in ("", "soon", "February 31 1987", "from February 30 to March 3 1987"):
            with self.subTest(text):
                self.assertIsNone(normalize_query_time(text))


if __name__ == "__main__":
    unittest.main()
