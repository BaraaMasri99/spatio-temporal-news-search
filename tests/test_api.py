"""HTTP contract tests, including actual retrieval with mocked Elasticsearch."""

from datetime import date, timedelta
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from dotenv import load_dotenv
from elasticsearch import ConnectionError, Elasticsearch
from fastapi.testclient import TestClient

from src.api import main
from src.extraction.geocoder import GAZETTEER
from src.retrieval import ranking
from tests.test_hybrid_ranking import QUERIES, stream
from tests.test_retrieval import VECTOR, hit, response


ROOT = Path(__file__).resolve().parents[1]
SEARCH_RESPONSE = json.loads((ROOT / "tests/fixtures/api_search_response.json").read_text(encoding="utf-8"))
PLACE_ROWS = [{"name": "Bahia", "count": 1, "location": {"lat": -12.29, "lon": -41.70}}]
START, END = date(1987, 2, 26), date(1987, 10, 20)
TIMELINE_ROWS = [{"date": (START + timedelta(days=i)).isoformat(), "count": int(i == 0)}
                 for i in range((END - START).days + 1)]
LONDON = {"lat": 51.5, "lon": -.12, "country": "united kingdom"}


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(main.app, raise_server_exceptions=False))
        self.enterContext(patch.object(main, "logger"))

    def assert_error(self, response, status, warnings=None):
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertEqual(set(body), {"error", "warnings"})
        self.assertTrue(body["error"])
        self.assertEqual(body["warnings"], warnings or [])
        return body

    def test_openapi_documents_all_four_routes_and_errors(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertEqual(set(paths), {"/autocomplete", "/search", "/georeferences", "/timeline"})
        for path, method in (("/autocomplete", "get"), ("/search", "post"), ("/georeferences", "post"), ("/timeline", "post")):
            with self.subTest(path=path):
                self.assertTrue({"200", "422", "503"} <= set(paths[path][method]["responses"]))

    @patch.object(main.autocomplete, "autocomplete", return_value=["BAHIA COCOA REVIEW"])
    def test_autocomplete_delegates_and_returns_title_list(self, service):
        for prefix in ("coc", "cocao", "opec oil"):
            result = self.client.get("/autocomplete", params={"q": prefix})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), {"suggestions": ["BAHIA COCOA REVIEW"], "warnings": []})
            service.assert_called_with(prefix)

    @patch.object(main.autocomplete, "Elasticsearch")
    def test_short_autocomplete_does_not_open_backend(self, backend):
        for prefix in ("", "co", "  co  "):
            result = self.client.get("/autocomplete", params={"q": prefix})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), {"suggestions": [], "warnings": []})
        backend.assert_not_called()
        self.assert_error(self.client.get("/autocomplete"), 422)
        self.assert_error(self.client.get("/autocomplete", params={"q": "coc", "limit": 100}), 422)

    @patch.object(ranking, "search", return_value=SEARCH_RESPONSE)
    def test_search_defaults_and_response_schema(self, service):
        query = {"text": "  cocoa harvest  "}
        result = self.client.post("/search", json=query)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), SEARCH_RESPONSE)
        self.assertEqual(service.call_args.args, (query, "D", 10))
        self.assertEqual(service.call_args.kwargs["analyzed_query"], {
            "text": "cocoa harvest", "time": "", "place": "", "time_range": None,
            "place_location": None, "warnings": [],
        })

    @patch.object(ranking, "search", return_value={"total": 0, "results": [], "warnings": []})
    def test_search_explicit_reference_date_and_limit_bounds(self, service):
        for limit in (1, 100):
            result = self.client.post("/search", json={"time": "last week", "reference_date": "1987-02-26", "variant": "C", "limit": limit})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(service.call_args.args[1:], ("C", limit))
            self.assertEqual(service.call_args.kwargs["analyzed_query"]["time_range"], {"start": "1987-02-16", "end": "1987-02-22"})

    @patch.object(ranking, "search")
    def test_invalid_search_requests(self, service):
        invalid = [
            {"text": None}, {"text": 123}, {"time": []}, {"place": False}, {"unknown": "x"},
            {"text": "oil", "variant": "E"}, {"text": "oil", "variant": "a"},
            *[{"text": "oil", "limit": value} for value in (0, 101, True, "10", 3.5, None)],
            *[{"text": "oil", "reference_date": value} for value in (None, 19870226, "1987-02-30", "19870226", "1987-02-26T00:00:00", "")],
        ]
        for query in invalid:
            with self.subTest(query=query):
                self.assert_error(self.client.post("/search", json=query), 422)
        for body in ("null", "[]", "{", ""):
            self.assert_error(self.client.post("/search", content=body, headers={"Content-Type": "application/json"}), 422)
        service.assert_not_called()

    @patch.object(ranking, "search")
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    def test_search_unusable_signals_any_variant(self, geocode, service):
        for variant in "ABCD":
            for query, warnings in (({}, []), ({"text": " \t "}, []), ({"time": "soon"}, ["Unresolved time: soon"]),
                                    ({"place": "1234"}, ["Unresolved place: 1234"])):
                self.assert_error(self.client.post("/search", json={**query, "variant": variant}), 422, warnings)
        service.assert_not_called()

    @patch.object(ranking, "Elasticsearch")
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    def test_partial_unresolved_query_keeps_warnings_and_uses_text(self, geocode, es):
        es.return_value.__enter__.return_value.search.return_value = response()
        result = self.client.post("/search", json={"text": "oil", "time": "soon", "place": "1234", "variant": "A"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {"total": 0, "results": [], "warnings": ["Unresolved time: soon", "Unresolved place: 1234"]})

    @patch.object(ranking, "Elasticsearch")
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=LONDON)
    def test_q5_ab_empty_success_without_backend(self, geocode, es):
        for variant in "AB":
            result = self.client.post("/search", json={"time": "15 June 1987", "place": "London", "variant": variant})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["total"], 0)
            self.assertEqual(result.json()["results"], [])
            self.assertIn("no usable text", result.json()["warnings"][0])
        es.assert_not_called()

    @unittest.skipUnless(GAZETTEER.is_file(), "GeoNames cache required")
    @patch.object(ranking, "Elasticsearch")
    @patch.object(ranking, "embed_query", return_value=VECTOR)
    @patch.object(ranking, "analyze_query", side_effect=AssertionError("query should be analyzed once by API"))
    def test_q1_to_q5_all_variants_real_analyzer_and_ranking(self, unused, embed, es):
        # Only ES and embedding inference are mocked here; actual API, analyzer,
        # candidate selection, weighting, ranking and response serialization run.
        backend = es.return_value.__enter__.return_value
        backend.search.return_value = response(hit(1, 1, VECTOR))
        for number, query in enumerate(QUERIES, 1):
            for variant in "ABCD":
                with self.subTest(query=number, variant=variant):
                    backend.reset_mock()
                    embed.reset_mock()
                    result = self.client.post("/search", json={**query, "variant": variant})
                    self.assertEqual(result.status_code, 200, result.text)
                    expected = []
                    if query.get("text"):
                        expected.append("bm25")
                        if variant in "BD":
                            expected.append("semantic")
                    if variant in "CD":
                        if query.get("time"):
                            expected.append("temporal")
                        if query.get("place"):
                            expected.append("spatial")
                    if "bm25" in expected and len(expected) > 1:
                        expected.append("rescore")
                    self.assertEqual([stream(call.kwargs["body"]) for call in backend.search.call_args_list], expected)
                    self.assertEqual(embed.called, "semantic" in expected)
                    self.assertEqual(result.json()["total"], int(bool(expected)))
                    self.assertEqual(bool(result.json()["warnings"]), not expected)
                    if expected:
                        self.assertEqual(set(result.json()["results"][0]), {"id", "title", "date", "snippet", "score", "geopoint"})

    def test_unfiltered_analytics_and_result_shapes(self):
        for path, module, name, key, rows in (
            ("/georeferences", main.georeferences, "top_georeferences", "places", PLACE_ROWS),
            ("/timeline", main.timeline, "daily_counts", "buckets", TIMELINE_ROWS),
        ):
            with patch.object(module, name, create=True, return_value=rows) as service:
                for query in ({}, {"text": "", "place": " \t "}):
                    result = self.client.post(path, json=query)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json(), {key: rows, "warnings": []})
                    service.assert_called_with(None)

    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=LONDON)
    def test_filtered_analytics_receives_shared_analyzer_output(self, geocode):
        for path, module, name, key in (
            ("/georeferences", main.georeferences, "top_georeferences", "places"),
            ("/timeline", main.timeline, "daily_counts", "buckets"),
        ):
            with patch.object(module, name, create=True, return_value=[]) as service:
                for raw, normalized_fields in (
                    ({"text": " cocoa "}, {"text": "cocoa", "time_range": None, "place_location": None}),
                    ({"time": "April 1987"}, {"time_range": {"start": "1987-04-01", "end": "1987-04-30"}, "place_location": None}),
                    ({"place": "London"}, {"time_range": None, "place_location": {"lat": 51.5, "lon": -.12}}),
                    ({"time": "15 June 1987", "place": "London"}, {"time_range": {"start": "1987-06-15", "end": "1987-06-15"}, "place_location": {"lat": 51.5, "lon": -.12}}),
                ):
                    result = self.client.post(path, json=raw)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json(), {key: [], "warnings": []})
                    analyzed = service.call_args.args[0]
                    for field, value in normalized_fields.items():
                        self.assertEqual(analyzed[field], value)

    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    def test_analytics_never_broadens_failed_filters(self, geocode):
        warnings = ["Unresolved time: soon", "Unresolved place: 1234"]
        for path, module, name, key in (
            ("/georeferences", main.georeferences, "top_georeferences", "places"),
            ("/timeline", main.timeline, "daily_counts", "buckets"),
        ):
            with patch.object(module, name, create=True, return_value=[]) as service:
                self.assert_error(self.client.post(path, json={"time": "soon", "place": "1234"}), 422, warnings)
                service.assert_not_called()
                result = self.client.post(path, json={"text": "oil", "time": "soon", "place": "1234"})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json(), {key: [], "warnings": warnings})
                query = service.call_args.args[0]
                self.assertEqual(query["text"], "oil")
                self.assertIsNone(query["time_range"])
                self.assertIsNone(query["place_location"])

    def test_analytics_invalid_requests(self):
        for path, module, name in (("/georeferences", main.georeferences, "top_georeferences"), ("/timeline", main.timeline, "daily_counts")):
            with patch.object(module, name, create=True) as service:
                for query in ({"text": None}, {"time": 1987}, {"place": []}, {"variant": "A"}, {"limit": 10}):
                    self.assert_error(self.client.post(path, json=query), 422)
                self.assert_error(self.client.post(path), 422)
                service.assert_not_called()

    def test_pending_analytics_is_503_not_an_empty_success(self):
        for path, module, name in (("/georeferences", main.georeferences, "top_georeferences"), ("/timeline", main.timeline, "daily_counts")):
            with patch.object(module, name, create=True, new=None):
                self.assert_error(self.client.post(path, json={}), 503)
                self.assert_error(self.client.post(path, json={"time": "soon"}), 422, ["Unresolved time: soon"])

    def test_backend_errors_on_every_route(self):
        routes = [
            ("/autocomplete", main.autocomplete, "autocomplete", None),
            ("/search", ranking, "search", {"text": "oil", "time": "soon"}),
            ("/georeferences", main.georeferences, "top_georeferences", {"text": "oil", "time": "soon"}),
            ("/timeline", main.timeline, "daily_counts", {"text": "oil", "time": "soon"}),
        ]
        for path, module, name, body in routes:
            for error in (ConnectionError("internal connection details"), TimeoutError("private timeout"), RuntimeError("incomplete search")):
                with patch.object(module, name, create=True, side_effect=error):
                    result = (self.client.get(path, params={"q": "coc"}) if body is None else self.client.post(path, json=body))
                    data = self.assert_error(result, 503, [] if body is None else ["Unresolved time: soon"])
                    self.assertNotIn(str(error), data["error"])

    @patch("src.retrieval.query_analyzer.geocode_query_place", side_effect=FileNotFoundError("private cache path"))
    def test_unavailable_geocoder_is_backend_error(self, geocode):
        for path in ("/search", "/georeferences", "/timeline"):
            self.assert_error(self.client.post(path, json={"place": "London"}), 503)

    @patch.object(main.autocomplete, "autocomplete", side_effect=KeyError("ELASTICSEARCH_URL"))
    def test_missing_elasticsearch_configuration(self, service):
        self.assert_error(self.client.get("/autocomplete", params={"q": "coc"}), 503)

    @patch.object(ranking, "search", side_effect=ValueError("sensitive internal details"))
    def test_unexpected_errors_are_sanitized(self, service):
        data = self.assert_error(self.client.post("/search", json={"text": "oil", "time": "soon"}), 500, ["Unresolved time: soon"])
        self.assertEqual(data["error"], "Internal server error")
        self.assert_error(self.client.get("/nonexistent"), 404)


@unittest.skipUnless(os.getenv("IR_TEST_REAL_API") == "1", "live Reuters API test is opt-in")
class LiveApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_dotenv(ROOT / ".env")
        with Elasticsearch(os.environ["ELASTICSEARCH_URL"], request_timeout=5, max_retries=0) as client:
            if client.info()["version"]["number"] != "8.19.26" or client.count(index="reuters21578")["count"] != 21578:
                raise RuntimeError("Build the full Reuters index on Elasticsearch 8.19.26 first")

    def test_live_search_and_autocomplete(self):
        with TestClient(main.app) as client:
            for prefix in ("co", "coc", "cocao", "opec oil"):
                result = client.get("/autocomplete", params={"q": prefix})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(bool(result.json()["suggestions"]), prefix != "co")
            for number, query in enumerate(QUERIES, 1):
                for variant in "ABCD":
                    with self.subTest(query=number, variant=variant):
                        result = client.post("/search", json={**query, "variant": variant})
                        self.assertEqual(result.status_code, 200, result.text)
                        self.assertLessEqual(len(result.json()["results"]), 10)
                        if number == 5:
                            self.assertEqual(bool(result.json()["results"]), variant in "CD")

    def test_live_analytics(self):
        if not callable(getattr(main.georeferences, "top_georeferences", None)) or not callable(getattr(main.timeline, "daily_counts", None)):
            self.skipTest("SCRUMIR-19 has not been integrated")
        with TestClient(main.app) as client:
            for query in ({}, {"text": "cocoa"}):
                places = client.post("/georeferences", json=query)
                self.assertEqual(places.status_code, 200, places.text)
                self.assertLessEqual(len(places.json()["places"]), 10)
                timeline = client.post("/timeline", json=query)
                self.assertEqual(timeline.status_code, 200, timeline.text)
                buckets = timeline.json()["buckets"]
                self.assertEqual([bucket["date"] for bucket in buckets], [bucket["date"] for bucket in TIMELINE_ROWS])
                if not query:
                    self.assertEqual(sum(bucket["count"] for bucket in buckets), 21578)
