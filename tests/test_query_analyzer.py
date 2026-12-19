"""Query analyzer tests with the shared temporal rules and GeoNames data."""

import unittest
from unittest.mock import patch

from src.extraction.geocoder import GAZETTEER
from src.retrieval.query_analyzer import analyze_query


class QueryAnalyzerTests(unittest.TestCase):
    """Check optional components, reference dates, validation and unresolved warnings."""
    def test_omitted_and_blank_components_have_no_warnings(self):
        expected = {
            "text": "", "time": "", "place": "",
            "time_range": None, "place_location": None, "warnings": [],
        }
        for query in ({}, {"text": "", "time": "", "place": ""}, {"time": " \t "}):
            with self.subTest(query=query):
                self.assertEqual(analyze_query(query), expected)

    def test_text_preserves_case_and_punctuation(self):
        query = {"text": "  OPEC\t oil prices? ", "variant": "D", "limit": 10}
        self.assertEqual(analyze_query(query)["text"], "OPEC oil prices?")
        self.assertEqual(query["text"], "  OPEC\t oil prices? ")

    def test_reference_dates_and_explicit_year(self):
        for time, reference, start, end in (
            ("last week", {}, "1987-10-12", "1987-10-18"),
            ("last week", {"reference_date": "1987-02-26"}, "1987-02-16", "1987-02-22"),
            ("April 1987", {"reference_date": "2026-12-17"}, "1987-04-01", "1987-04-30"),
        ):
            with self.subTest(time=time, reference=reference):
                result = analyze_query({"time": time, **reference})
                self.assertEqual(result["time_range"], {"start": start, "end": end})
                self.assertEqual(result["warnings"], [])

    def test_unresolved_inputs_warn_and_keep_text(self):
        for time in ("soon", "February 31 1987"):
            with self.subTest(time=time):
                result = analyze_query({"text": "oil", "time": time, "place": "1234"})
                self.assertEqual(result["text"], "oil")
                self.assertEqual(result["time"], time)
                self.assertEqual(result["place"], "1234")
                self.assertIsNone(result["time_range"])
                self.assertIsNone(result["place_location"])
                self.assertEqual(result["warnings"], [f"Unresolved time: {time}", "Unresolved place: 1234"])

    def test_invalid_input(self):
        for query, field in (
            ([], "query"), ({"text": None}, "text"), ({"time": 1987}, "time"), ({"place": []}, "place"),
            *[({"reference_date": value}, "reference_date") for value in (
                None, 19871020, "", "19871020", "1987-02-30", "1987-10-20T00:00:00",
            )],
        ):
            with self.subTest(query=query):
                with self.assertRaisesRegex(ValueError, field):
                    analyze_query(query)

    def test_geocoder_failure_is_not_an_unresolved_place(self):
        with patch("src.retrieval.query_analyzer.geocode_query_place", side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):
                analyze_query({"place": "London"})


@unittest.skipUnless(GAZETTEER.is_file(), "build the SCRUMIR-10 GeoNames extract first")
class QueryAnalyzerIntegrationTests(unittest.TestCase):
    """Check mandatory tuples against the actual temporal normalizer and geocoder."""
    def test_required_queries(self):
        for key, text, time, place, dates, point in (
            ("Q1", "cocoa harvest", "February 1987", "Brazil", ("1987-02-01", "1987-02-28"), (-10, -55)),
            ("Q2", "oil prices OPEC", "last week of March 1987", "Persian Gulf",
             ("1987-03-25", "1987-03-31"), (27, 51)),
            ("Q3", "interest rates", "", "Tokyo", None, (35.7, 139.7)),
            ("Q4", "grain exports", "April 1987", "", ("1987-04-01", "1987-04-30"), None),
            ("Q5", "", "15 June 1987", "London", ("1987-06-15", "1987-06-15"), (51.5, -0.1)),
        ):
            with self.subTest(key=key):
                query = {"text": text, "time": time, "place": place}
                result = analyze_query(query)
                self.assertEqual(set(result), {*query, "time_range", "place_location", "warnings"})
                self.assertEqual({field: result[field] for field in query}, query)
                self.assertEqual(result["time_range"], dict(zip(("start", "end"), dates)) if dates else None)
                self.assertEqual(result["warnings"], [])
                if point is None:
                    self.assertIsNone(result["place_location"])
                else:
                    location = result["place_location"]
                    self.assertEqual(set(location), {"lat", "lon"})
                    self.assertAlmostEqual(location["lat"], point[0], delta=1)
                    self.assertAlmostEqual(location["lon"], point[1], delta=1)

    def test_unknown_place_preserves_resolved_time(self):
        result = analyze_query({"time": "April 1987", "place": "nowhereville"})
        self.assertIsNone(result["place_location"])
        self.assertEqual(result["time_range"], {"start": "1987-04-01", "end": "1987-04-30"})
        self.assertEqual(result["warnings"], ["Unresolved place: nowhereville"])
