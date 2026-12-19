"""Controlled filter tests, disposable aggregation checks and live Reuters checks."""

from collections import Counter
from datetime import date, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from dotenv import load_dotenv
from elasticsearch import Elasticsearch, helpers

from src.analytics import _filters
from src.analytics.georeferences import (
    top_georeferences, top_georeferences_with_warnings, top_reuters_places,
)
from src.analytics.timeline import daily_counts, daily_counts_with_warnings
from src.extraction import geocoder

ROOT = Path(__file__).resolve().parents[1]
SERVICES = (top_georeferences_with_warnings, daily_counts_with_warnings)


class FilterTests(unittest.TestCase):
    """Exercise query-to-filter construction and unresolved-component behavior."""
    def test_unfiltered(self):
        for query in (None, {}, {"text": " ", "place": "", "time": "\t"}):
            self.assertEqual(_filters.build_filters(query), ({"match_all": {}}, []))

    @patch("src.analytics._filters.Elasticsearch")
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    def test_unresolved_and_malformed_never_search(self, resolve, client):
        for service in SERVICES:
            for q in ({"place": "Atlantis"}, {"time": "unknown-time"},
                      {"time": "unknown-time", "place": "Atlantis"}):
                with self.assertRaises(_filters.UnresolvedFilters) as raised:
                    service(q)
                self.assertEqual(raised.exception.warnings,
                                 [f"Unresolved {k}: {v}" for k, v in q.items()])
            for q in ([], {"text": 1}, {"time": None}, {"place": []}, {"typo": "oil"}):
                with self.assertRaises(ValueError):
                    service(q)
        client.assert_not_called()

    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value={"lat": 1, "lon": 2})
    def test_unsupported_metadata(self, resolve):
        warning = ["Unsupported analytics place: UnknownFeature"]
        q = {"place": "UnknownFeature"}
        with self.assertRaises(_filters.UnresolvedFilters) as error:
            _filters.build_filters(q)
        self.assertEqual(error.exception.warnings, warning)
        filtered, warnings = _filters.build_filters({**q, "text": "oil"})
        self.assertEqual(warnings, warning)
        self.assertEqual(filtered, _filters.build_filters({"text": "oil"})[0])

    @patch("src.analytics._filters.Elasticsearch")
    def test_elasticsearch_failures(self, client):
        search = client.return_value.__enter__.return_value.search
        search.side_effect = ConnectionError("offline")
        with self.assertRaises(ConnectionError):
            daily_counts(None)
        search.side_effect = None
        search.return_value = {"timed_out": True}
        with self.assertRaises(TimeoutError):
            top_georeferences(None)


class LiveTests(unittest.TestCase):
    """Share the Elasticsearch connection and temporary geocoder cache for real analytics cases."""
    @classmethod
    def setUpClass(cls):
        load_dotenv(ROOT / ".env")
        cls.client = Elasticsearch(os.environ["ELASTICSEARCH_URL"])
        cls.addClassCleanup(cls.client.close)
        tmp = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.enterClassContext(patch.object(geocoder, "LOOKUP_CACHE", Path(tmp) / "cache.jsonl"))
        geocoder._cache.cache_clear()
        cls.addClassCleanup(geocoder._cache.cache_clear)


class DisposableTests(LiveTests):
    """Use a disposable index to check distinct parent counts and date bounds."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        index = "scrumir-19-test-" + uuid4().hex
        definition = json.loads((ROOT / "src/indexing/mapping.json").read_text(encoding="utf-8"))
        cls.client.indices.create(index=index, **definition)
        cls.addClassCleanup(cls.client.indices.delete, index=index)
        cls.enterClassContext(patch.object(_filters, "INDEX", index))

        def ref(name, lat):
            return {"text": name, "location": {"lat": lat, "lon": 0}, "country": None}

        # A has more mentions, B has more parent documents.
        rows = [
            ("1987-02-26T00:00:00", 0, [ref("A", 0)] * 5 + [ref("B", 10)]),
            ("1987-02-26T23:59:59", 4, [ref("B", 20)]),
            ("1987-02-27T00:00:00", 5, [ref("C", 0)]),
            ("1987-10-20T23:59:59", 0, [ref("D", 0)]),
        ]
        for i, (stamp, lat, refs) in enumerate(rows):
            cls.client.index(index=index, id=str(i), document={
                "title": "Cocoa" if i == 0 else "", "content": "Cocoa" if i else "",
                "date": stamp, "geopoint": {"lat": lat, "lon": 0},
                "georeferences": refs, "places": ["label", "label"],
            })
        cls.client.indices.refresh(index=index)

    def test_distinct_parents_order_centroid_and_labels(self):
        places = top_georeferences(None)
        self.assertEqual([(p["name"], p["count"]) for p in places],
                         [("B", 2), ("A", 1), ("C", 1), ("D", 1)])
        self.assertAlmostEqual(places[0]["location"]["lat"], 15, places=5)
        self.assertEqual(top_reuters_places(), [{"label": "label", "count": 4}])

    def test_final_second(self):
        q = {"text": "cocoa", "time": "26 February 1987"}
        self.assertEqual(daily_counts(q)[0]["count"], 2)
        self.assertEqual([p["name"] for p in top_georeferences(q)], ["B", "A"])
        self.assertEqual(daily_counts(None)[-1]["count"], 1)

    def test_no_hits(self):
        q = {"text": "zzxyzzzz"}
        self.assertEqual(top_georeferences(q), [])
        buckets = daily_counts(q)
        self.assertEqual(len(buckets), 237)
        self.assertTrue(all(b["count"] == 0 for b in buckets))


class PlaceIdentityTests(LiveTests):
    """Verify country, city and region matching on the same nested mention."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.index = "scrumir-19-place-" + uuid4().hex
        definition = json.loads((ROOT / "src/indexing/mapping.json").read_text(encoding="utf-8"))
        cls.client.indices.create(index=cls.index, **definition)
        cls.addClassCleanup(cls.client.indices.delete, index=cls.index)
        cls.enterClassContext(patch.object(_filters, "INDEX", cls.index))

        def ref(text, country, lat, lon):
            return {"text": text, "country": country, "location": {"lat": lat, "lon": lon}}

        london = ref("London", "united kingdom", 51.50853, -0.12574)
        other = ref("Manchester", "united kingdom", 53.48095, -2.23743)
        rows = {
            "salvador": [ref("Salvador", "brazil", -12.97563, -38.49096)],
            "uk": [london],
            "canada": [ref("London", "canada", 42.98339, -81.23304)],
            "other": [other],
            "split": [other, dict(london, country="canada")],
            "different": [ref("London", "united kingdom", 51.50854, -0.12574)],
            "gulf": [ref("Gulf", None, 27, 51)],
            "us": [ref("U.S. Gulf", None, 28.5, -91)],
            "wrong_country": [ref("Gulf", "iran", 27, 51)],
            "historical": [ref("Bonn", "west germany", 50.73438, 7.09549)],
        }
        for key, refs in rows.items():
            cls.client.index(index=cls.index, id=key, document={
                "date": "1987-02-26T23:59:59", "georeferences": refs,
                "places": ["brazil"], "geopoint": {"lat": 27, "lon": 51},
            })
        cls.client.indices.refresh(index=cls.index)

    def test_nested_identity(self):
        for place, key in [("Brazil", "salvador"), ("London", "uk"), ("London, Ontario", "canada"),
                           ("Persian Gulf", "gulf"), ("Arabian Gulf", "gulf"), ("West Germany", "historical")]:
            with self.subTest(place=place):
                query, warnings = _filters.build_filters({"place": place})
                self.assertEqual(warnings, [])
                hits = self.client.search(index=self.index, query=query)["hits"]["hits"]
                self.assertEqual([h["_id"] for h in hits], [key])

    def test_stored_point_precision(self):
        hit = self.client.search(index=self.index, query={"ids": {"values": ["uk"]}},
                                 aggs={"refs": {"nested": {"path": "georeferences"},
                                                "aggs": {"center": {"geo_centroid": {
                                                    "field": "georeferences.location"}}}}})
        stored = hit["aggregations"]["refs"]["center"]["location"]
        self.assertLessEqual(abs(stored["lat"] - 51.50853), _filters.POINT_STEP)
        self.assertLessEqual(abs(stored["lon"] + 0.12574), _filters.POINT_STEP)


class ReutersTests(LiveTests):
    """Compare measured fixtures and totals against the real Reuters index."""
    def test_map_fixture(self):
        fixture = json.loads((ROOT / "tests/fixtures/analytics_map.json").read_text())
        result = top_georeferences_with_warnings(fixture["input"])
        self.assertEqual(set(result), {"places", "warnings"})
        self.assertEqual(result["warnings"], [])
        self.assertEqual(len(result["places"]), 10)
        for p, expected in zip(result["places"], fixture["response"]["places"], strict=True):
            self.assertEqual(set(p), {"name", "count", "location"})
            self.assertEqual((p["name"], p["count"]), (expected["name"], expected["count"]))
            for key, bound in (("lat", 90), ("lon", 180)):
                self.assertLessEqual(abs(p["location"][key]), bound)
                self.assertAlmostEqual(p["location"][key], expected["location"][key], places=5)
        self.assertEqual(top_reuters_places()[0], {"label": "usa", "count": 12541})

    def test_timeline_fixture(self):
        fixture = json.loads((ROOT / "tests/fixtures/analytics_timeline.json").read_text())
        result = daily_counts_with_warnings(fixture["input"])
        self.assertEqual(result, fixture["response"])
        days = result["buckets"]
        self.assertEqual([b["date"] for b in days],
                         [(date(1987, 2, 26) + timedelta(days=i)).isoformat() for i in range(237)])
        self.assertEqual(days[-1], {"date": "1987-10-20", "count": 852})
        self.assertIn(0, [b["count"] for b in days])
        self.assertEqual(sum(b["count"] for b in days), 21578)

    def test_filter_totals_against_independent_counts(self):
        text = {"multi_match": {"query": "cocoa", "fields": ["title", "content"]}}
        april = {"range": {"date": {"gte": "1987-04-01T00:00:00", "lt": "1987-05-01T00:00:00"}}}
        for q, clauses in [({"text": "cocoa"}, [text]), ({"time": "April 1987"}, [april])]:
            expected = self.client.count(index="reuters21578", query={"bool": {"must": clauses}})["count"]
            buckets = daily_counts(q)
            self.assertEqual(len(buckets), 237)
            self.assertEqual(sum(b["count"] for b in buckets), expected)
            self.assertTrue(all(p["count"] <= expected for p in top_georeferences(q)))

    def test_course_queries_against_source_mentions(self):
        # Retrieve candidates without a geographical filter and check raw coordinates in Python.
        cases = [
            ("cocoa harvest", "February 1987", "Brazil", "1987-02-01", "1987-02-28",
             "brazil", None, {"1"}),
            ("oil prices OPEC", "last week of March 1987", "Persian Gulf", "1987-03-25", "1987-03-31",
             None, {"lat": 27, "lon": 51}, {"9208", "9718", "9801", "10487", "10669", "11149"}),
            ("", "15 June 1987", "London", "1987-06-15", "1987-06-15",
             "united kingdom", {"lat": 51.50853, "lon": -0.12574}, {"18397", "18415"}),
        ]
        for text, time, place, start, end, country, point, expected in cases:
            q = {"text": text, "time": time, "place": place}
            clauses = [{"range": {"date": {"gte": start, "lte": end, "format": "yyyy-MM-dd"}}}]
            if text:
                clauses.append({"multi_match": {"fields": ["title", "content"], "query": text}})
            ids, days, names = set(), Counter(), Counter()
            for hit in helpers.scan(self.client, index="reuters21578", query={
                    "query": {"bool": {"filter": clauses}}, "_source": ["date", "georeferences"]}):
                doc = hit["_source"]
                refs = doc.get("georeferences", [])
                if any(r.get("country") == country and (point is None or r["location"] == point)
                       for r in refs):
                    ids.add(hit["_id"])
                    days[doc["date"][:10]] += 1
                    names.update({r["text"] for r in refs})
            self.assertEqual(ids, expected)
            query, warnings = _filters.build_filters(q)
            self.assertEqual(warnings, [])
            hits = self.client.search(index="reuters21578", query=query, source=False)["hits"]["hits"]
            self.assertEqual({h["_id"] for h in hits}, ids)
            buckets = daily_counts(q)
            self.assertEqual(len(buckets), 237)
            self.assertEqual({b["date"]: b["count"] for b in buckets if b["count"]}, dict(days))
            self.assertEqual([(p["name"], p["count"]) for p in top_georeferences(q)],
                             sorted(names.items(), key=lambda x: (-x[1], x[0]))[:10])

    def test_place_only(self):
        self.assertEqual(sum(b["count"] for b in daily_counts({"place": "Tokyo"})), 416)

    def test_partial_warnings(self):
        for service in SERVICES:
            for q in ({"text": "cocoa"}, {"time": "April 1987"}):
                result = service({**q, "place": "nowhereville"})
                self.assertEqual(result.pop("warnings"), ["Unresolved place: nowhereville"])
                self.assertEqual(result, {k: v for k, v in service(q).items() if k != "warnings"})
