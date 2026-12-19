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

from src.analytics import _filters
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
ANALYTICS_PATHS = ("/georeferences", "/timeline")


def analytics_response(**kwargs):
    """Simulate raw ES aggregations, leaving SCRUMIR-19's parsing and filters real."""
    if "mentions" in kwargs["aggs"]:
        buckets = [{"key": row["name"], "doc_count": 3,
                    "articles": {"doc_count": row["count"]},
                    "center": {"location": row["location"]}} for row in PLACE_ROWS]
        aggregations = {"mentions": {"names": {"buckets": buckets}}}
    else:
        buckets = [{"key_as_string": row["date"], "doc_count": row["count"]} for row in TIMELINE_ROWS]
        aggregations = {"days": {"buckets": buckets}}
    return {"timed_out": False, "aggregations": aggregations}


class ApiTests(unittest.TestCase):
    """Validate HTTP contracts, warnings, errors and service handoffs with controlled backend responses."""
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

    @patch.object(_filters, "Elasticsearch")
    def test_unfiltered_analytics_and_result_shapes(self, es):
        backend = es.return_value.__enter__.return_value
        backend.search.side_effect = analytics_response
        for path, module, name, key, rows in (
            ("/georeferences", main.georeferences, "top_georeferences_with_warnings", "places", PLACE_ROWS),
            ("/timeline", main.timeline, "daily_counts_with_warnings", "buckets", TIMELINE_ROWS),
        ):
            with patch.object(module, name, wraps=getattr(module, name)) as service:
                for query in ({}, {"text": "", "place": " \t "}):
                    service.reset_mock()
                    backend.reset_mock()
                    result = self.client.post(path, json=query)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json(), {key: rows, "warnings": []})
                    service.assert_called_once_with(query)
                    backend.search.assert_called_once()
                    request = backend.search.call_args.kwargs
                    self.assertEqual(request["query"], {"match_all": {}})
                    self.assertEqual(request["size"], 0)
                    if key == "places":
                        names = request["aggs"]["mentions"]["aggs"]["names"]
                        self.assertEqual(names["aggs"]["articles"], {"reverse_nested": {}})
                        self.assertEqual(names["terms"]["order"][0], {"articles": "desc"})
                    else:
                        histogram = request["aggs"]["days"]["date_histogram"]
                        self.assertEqual(histogram["calendar_interval"], "1d")
                        self.assertEqual(histogram["min_doc_count"], 0)
                        self.assertEqual(histogram["extended_bounds"], {"min": "1987-02-26", "max": "1987-10-20"})

    @unittest.skipUnless(GAZETTEER.is_file(), "GeoNames cache required")
    @patch.object(_filters, "Elasticsearch")
    @patch.object(_filters, "analyze_query", wraps=_filters.analyze_query)
    def test_q1_to_q5_analytics_real_filters(self, analyze, es):
        backend = es.return_value.__enter__.return_value
        backend.search.side_effect = analytics_response
        for path in ANALYTICS_PATHS:
            for query in QUERIES:
                with self.subTest(path=path, query=query):
                    analyze.reset_mock()
                    backend.reset_mock()
                    result = self.client.post(path, json=query)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json()["warnings"], [])
                    analyze.assert_called_once_with(query)
                    backend.search.assert_called_once()
                    request = backend.search.call_args.kwargs
                    expected = [kind for field, kind in (("text", "multi_match"), ("time", "range"), ("place", "nested")) if query.get(field)]
                    self.assertEqual([next(iter(clause)) for clause in request["query"]["bool"]["filter"]], expected)
                    self.assertEqual(request["size"], 0)
                    self.assertFalse(request["allow_partial_search_results"])

    @patch.object(_filters, "Elasticsearch")
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    def test_analytics_never_broadens_failed_filters(self, geocode, es):
        warnings = ["Unresolved time: soon", "Unresolved place: 1234"]
        backend = es.return_value.__enter__.return_value
        backend.search.side_effect = analytics_response
        for path in ANALYTICS_PATHS:
            backend.reset_mock()
            data = self.assert_error(self.client.post(path, json={"time": "soon", "place": "1234"}), 422, warnings)
            self.assertEqual(data["error"], "No supplied analytics filter could be resolved")
            backend.search.assert_not_called()
            result = self.client.post(path, json={"text": "oil", "time": "soon", "place": "1234"})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["warnings"], warnings)
            self.assertEqual(backend.search.call_args.kwargs["query"], {"bool": {"filter": [
                {"multi_match": {"query": "oil", "fields": ["title", "content"], "operator": "or"}},
            ]}})

    @patch.object(_filters, "Elasticsearch")
    def test_analytics_invalid_requests(self, es):
        for path in ANALYTICS_PATHS:
            for query in ({"text": None}, {"time": 1987}, {"place": []}, {"variant": "A"}, {"limit": 10}):
                self.assert_error(self.client.post(path, json=query), 422)
            self.assert_error(self.client.post(path), 422)
        es.assert_not_called()

    @patch.object(_filters, "Elasticsearch")
    @patch.object(_filters, "_place_metadata", return_value=None)
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=LONDON)
    def test_unsupported_analytics_place_is_reported(self, geocode, metadata, es):
        backend = es.return_value.__enter__.return_value
        backend.search.side_effect = analytics_response
        for path in ANALYTICS_PATHS:
            backend.reset_mock()
            self.assert_error(self.client.post(path, json={"place": "UnknownFeature"}), 422,
                              ["Unsupported analytics place: UnknownFeature"])
            backend.search.assert_not_called()
            result = self.client.post(path, json={"text": "oil", "place": "UnknownFeature"})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["warnings"], ["Unsupported analytics place: UnknownFeature"])

    def test_analytics_service_input_errors_are_422(self):
        for path, module, name in (("/georeferences", main.georeferences, "top_georeferences_with_warnings"),
                                   ("/timeline", main.timeline, "daily_counts_with_warnings")):
            with patch.object(module, name, side_effect=ValueError("internal validation detail")):
                self.assert_error(self.client.post(path, json={"text": "oil"}), 422)

    def test_retrieval_backend_errors(self):
        routes = [
            ("/autocomplete", main.autocomplete, "autocomplete", None),
            ("/search", ranking, "search", {"text": "oil", "time": "soon"}),
        ]
        for path, module, name, body in routes:
            for error in (ConnectionError("internal connection details"), TimeoutError("private timeout"), RuntimeError("incomplete search")):
                with patch.object(module, name, side_effect=error):
                    result = (self.client.get(path, params={"q": "coc"}) if body is None else self.client.post(path, json=body))
                    data = self.assert_error(result, 503, [] if body is None else ["Unresolved time: soon"])
                    self.assertNotIn(str(error), data["error"])

    @patch.object(_filters, "Elasticsearch")
    def test_analytics_backend_errors_preserve_warnings(self, es):
        backend = es.return_value.__enter__.return_value
        for path in ANALYTICS_PATHS:
            for error in (ConnectionError("internal connection details"), TimeoutError("private timeout"), RuntimeError("backend failed")):
                backend.search.side_effect = error
                data = self.assert_error(self.client.post(path, json={"text": "oil", "time": "soon"}), 503,
                                         ["Unresolved time: soon"])
                self.assertNotIn(str(error), data["error"])
            backend.search.side_effect = None
            backend.search.return_value = {"timed_out": True}
            self.assert_error(self.client.post(path, json={"text": "oil", "time": "soon"}), 503,
                              ["Unresolved time: soon"])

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
    """Exercise all four real services on the populated Reuters index when enabled."""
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
        with TestClient(main.app) as client:
            for query in ({}, {"text": "cocoa"}, *QUERIES):
                places = client.post("/georeferences", json=query)
                self.assertEqual(places.status_code, 200, places.text)
                self.assertLessEqual(len(places.json()["places"]), 10)
                timeline = client.post("/timeline", json=query)
                self.assertEqual(timeline.status_code, 200, timeline.text)
                buckets = timeline.json()["buckets"]
                self.assertEqual([bucket["date"] for bucket in buckets], [bucket["date"] for bucket in TIMELINE_ROWS])
                self.assertEqual(places.json()["warnings"], [])
                self.assertEqual(timeline.json()["warnings"], [])
                self.assertTrue(all(place["count"] <= sum(bucket["count"] for bucket in buckets) for place in places.json()["places"]))
                if not query:
                    self.assertEqual(sum(bucket["count"] for bucket in buckets), 21578)
