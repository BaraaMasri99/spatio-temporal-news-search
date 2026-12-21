"""SCRUMIR-18 scoring, candidate isolation and live Elasticsearch checks."""

from datetime import date
import json
import math
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from dotenv import load_dotenv
from elasticsearch import Elasticsearch

from src.extraction.embeddings import embed_articles
from src.extraction.geocoder import GAZETTEER
from src.retrieval import ranking
from src.retrieval.query_builder import build_spatial_query, build_temporal_query
from tests.test_retrieval import VECTOR, ORTHOGONAL, hit, response


POINT = {"lat": 0.0, "lon": 0.0}
RANGE = {"start": "1987-06-15", "end": "1987-06-20"}
QUERIES = [
    {"text": "cocoa harvest", "time": "February 1987", "place": "Brazil"},
    {"text": "oil prices OPEC", "time": "last week of March 1987", "place": "Persian Gulf"},
    {"text": "interest rates", "place": "Tokyo"},
    {"text": "grain exports", "time": "April 1987"},
    {"time": "15 June 1987", "place": "London"},
]


def article_hit(article_id, score, vector=None, publication="1987-06-15T23:59:59", point=POINT):
    """Make a controlled Elasticsearch candidate hit with useful ranking fields."""
    result = hit(article_id, score, vector, publication)
    result["_source"]["geopoint"] = point
    return result


def stream(body):
    """Identify the independent ES stream or candidate-union BM25 rescore."""
    if "knn" in body:
        return "semantic"
    query = body["query"]
    if "exists" in query:
        return {"date": "temporal", "geopoint": "spatial"}[query["exists"]["field"]]
    return "rescore" if "bool" in query else "bm25"


class DistanceTests(unittest.TestCase):
    """Check date distances, great-circle distance, Gaussian scores and candidate requests."""
    def test_calendar_day_distance(self):
        for publication, expected in (("1987-06-14T23:59:59", 1), ("1987-06-15T00:00:00", 0),
                                      ("1987-06-20T23:59:59", 0), ("1987-06-21T00:00:00", 1),
                                      ("1987-06-27T00:00:00", 7), (None, None), ("bad", None)):
            with self.subTest(publication=publication):
                self.assertEqual(ranking.temporal_distance(publication, RANGE), expected)
        point = {"start": "1987-06-15", "end": "1987-06-15"}
        self.assertEqual(ranking.temporal_distance("1987-06-22T08:00:00", point), 7)

    def test_great_circle_distance(self):
        self.assertEqual(ranking.geographic_distance(POINT, POINT), 0)
        self.assertAlmostEqual(ranking.geographic_distance(POINT, {"lat": 0, "lon": 1}), 111.195, places=3)
        self.assertAlmostEqual(ranking.geographic_distance({"lat": 0, "lon": 179}, {"lat": 0, "lon": -179}), 222.390, places=3)
        self.assertAlmostEqual(ranking.geographic_distance(POINT, {"lat": 0, "lon": 180}), math.pi * ranking.EARTH_RADIUS_KM)
        for point in (None, {}, {"lat": 91, "lon": 0}, {"lat": 0, "lon": float("nan")}, {"lat": "0", "lon": 0}):
            self.assertIsNone(ranking.geographic_distance(point, POINT))

    def test_gaussian_scales_and_missing_document_values(self):
        for scale in (7, 500):
            self.assertEqual(ranking.gaussian_score(0, scale), 1)
            self.assertAlmostEqual(ranking.gaussian_score(scale, scale), math.exp(-.5))
            self.assertAlmostEqual(ranking.gaussian_score(2 * scale, scale), math.exp(-2))
            self.assertEqual(ranking.gaussian_score(None, scale), 0)
            self.assertGreater(ranking.gaussian_score(3 * scale, scale), 0)

    def test_distance_candidate_requests(self):
        temporal = build_temporal_query(RANGE)
        script = temporal["sort"][0]["_script"]["script"]
        epoch = date(1970, 1, 1)
        self.assertEqual(script["params"], {key: (date.fromisoformat(value) - epoch).days for key, value in RANGE.items()})
        self.assertEqual(temporal["query"], {"exists": {"field": "date"}})
        spatial = build_spatial_query(POINT, True)
        self.assertEqual(spatial["query"], {"exists": {"field": "geopoint"}})
        self.assertEqual(spatial["sort"][0]["_geo_distance"], {"geopoint": POINT, "order": "asc", "unit": "km", "distance_type": "arc"})
        self.assertNotIn("content_vector", temporal["_source"])
        self.assertIn("content_vector", spatial["_source"])
        self.assertEqual(temporal["size"], spatial["size"])
        self.assertEqual(temporal["size"], 500)


class HybridTests(unittest.TestCase):
    """Verify C/D stream isolation, cross-stream scoring, weight redistribution and ties."""
    @patch.object(ranking, "embed_query")
    def test_c_union_and_ranking_without_semantics(self, embed):
        client = Mock()
        far = {"lat": 0, "lon": 20}
        client.search.side_effect = [
            response(article_hit(1, 10, VECTOR, "1987-03-01T00:00:00", far)),
            response(article_hit(2, None, ORTHOGONAL), article_hit(3, None, None, point=None)),
            response(article_hit(2, None, ORTHOGONAL), article_hit(4, None, None, None)),
            response(hit(1, 10), hit(2, 9), hit(3, 0), hit(4, 0)),
        ]
        query = {"text": "cocoa", "time_range": RANGE, "place_location": POINT}
        candidates, vector = ranking.collect_candidates(client, query, "C", "test")
        results = ranking.rank_candidates(candidates, vector, "C", query=query)
        embed.assert_not_called()
        self.assertIsNone(vector)
        self.assertEqual(set(candidates), {"1", "2", "3", "4"})
        self.assertEqual(results[0]["id"], "2")  # better time/place beats higher BM25
        bm25, temporal, spatial = (ranking.WEIGHTS[s] for s in ("bm25", "temporal", "spatial"))
        self.assertAlmostEqual(results[0]["score"], (.9 * bm25 + temporal + spatial) / (bm25 + temporal + spatial))
        self.assertEqual([stream(call.kwargs["body"]) for call in client.search.call_args_list], ["bm25", "temporal", "spatial", "rescore"])
        self.assertTrue(all("content_vector" not in call.kwargs["body"].get("_source", []) for call in client.search.call_args_list[:-1]))

    @patch.object(ranking, "embed_query", return_value=VECTOR)
    def test_d_four_signals_and_cross_stream_scores(self, embed):
        client = Mock()
        client.search.side_effect = [
            response(article_hit(1, 10, ORTHOGONAL, "1987-06-27T00:00:00", None)),
            response(article_hit(2, 1, VECTOR, None, None)),
            response(article_hit(3, None, VECTOR)),
            response(article_hit(3, None, VECTOR), article_hit(4, None, point=POINT, publication=None)),
            response(hit(1, 10), hit(2, 0), hit(3, 5), hit(4, 0)),
        ]
        query = {"text": "cocoa", "time_range": RANGE, "place_location": POINT}
        candidates, vector = ranking.collect_candidates(client, query, "D", "test")
        results = ranking.rank_candidates(candidates, vector, "D", query=query)
        embed.assert_called_once_with("cocoa")
        self.assertEqual(len(candidates), 4)
        self.assertEqual([stream(call.kwargs["body"]) for call in client.search.call_args_list], ["bm25", "semantic", "temporal", "spatial", "rescore"])
        scores = {doc["id"]: doc["score"] for doc in results}
        bm25, semantic, temporal, spatial = (ranking.WEIGHTS[s] for s in ("bm25", "semantic", "temporal", "spatial"))
        total_weight = bm25 + semantic + temporal + spatial
        time_decay = math.exp(-.5 * (7 / ranking.TEMPORAL_SCALE) ** 2)
        self.assertAlmostEqual(scores["1"], (bm25 + .5 * semantic + temporal * time_decay) / total_weight)
        self.assertAlmostEqual(scores["2"], semantic / total_weight)
        self.assertAlmostEqual(scores["3"], (.5 * bm25 + semantic + temporal + spatial) / total_weight)
        self.assertAlmostEqual(scores["4"], spatial / total_weight)
        self.assertEqual(results[0]["id"], "3")

    @patch.object(ranking, "embed_query")
    def test_q5_renormalizes_and_never_embeds(self, embed):
        query = {"text": "", "time_range": RANGE, "place_location": POINT}
        for variant in ("C", "D"):
            client = Mock()
            client.search.side_effect = [response(article_hit(10, None, point=None)), response(article_hit(2, None, publication=None))]
            candidates, vector = ranking.collect_candidates(client, query, variant, "test")
            results = ranking.rank_candidates(candidates, vector, variant, query=query)
            self.assertEqual([doc["id"] for doc in results], ["10", "2"])
            self.assertEqual([doc["score"] for doc in results], [.5, .5])
            self.assertEqual([stream(call.kwargs["body"]) for call in client.search.call_args_list], ["temporal", "spatial"])
        embed.assert_not_called()

    def test_single_signal_and_missing_fields(self):
        candidates = {"1": article_hit(1, None, point=None), "2": article_hit(2, None, publication=None)}
        for query in ({"time_range": RANGE}, {"place_location": POINT}):
            result = ranking.rank_candidates(candidates, None, "D", query=query)
            self.assertEqual([doc["score"] for doc in result], [1, 0])
        result = ranking.rank_candidates(candidates, None, "C", query={"time_range": RANGE, "place_location": POINT})
        self.assertEqual([doc["score"] for doc in result], [.5, .5])

    def test_ties_by_date_then_numeric_id(self):
        hits = [article_hit(10, None), article_hit(2, None), article_hit(1, None, publication="1987-06-14T00:00:00"),
                article_hit(20, None, publication="1987-06-16T00:00:00")]
        results = ranking.rank_candidates({h["_id"]: h for h in hits}, None, "C", query={"place_location": POINT})
        self.assertEqual([doc["id"] for doc in results], ["20", "2", "10", "1"])

    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    @patch.object(ranking, "embed_query")
    def test_unresolved_queries(self, embed, geocode):
        client = Mock()
        result = ranking.search({"time": "soon", "place": "1234"}, "D", 10, client=client)
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["warnings"][:2], ["Unresolved time: soon", "Unresolved place: 1234"])
        self.assertIn("no usable", result["warnings"][2])
        client.search.assert_not_called()
        client.search.return_value = response(article_hit(1, None))
        result = ranking.search({"time": "15 June 1987", "place": "1234"}, "C", 10, client=client)
        self.assertEqual(result["warnings"], ["Unresolved place: 1234"])
        self.assertEqual(result["results"][0]["score"], 1)
        self.assertEqual(stream(client.search.call_args.kwargs["body"]), "temporal")
        embed.assert_not_called()

    @patch.object(ranking, "embed_query", return_value=VECTOR)
    def test_full_d_union_caps_and_no_lexical_matches(self, embed):
        client = Mock()
        client.search.side_effect = [response(), *[response(*(article_hit(i, None, VECTOR) for i in range(start, start + 500))) for start in (1, 501, 1001)],
                                     response(*(hit(i, 0) for i in range(1, 1501)))]
        query = {"text": "unknown", "time_range": RANGE, "place_location": POINT}
        candidates, vector = ranking.collect_candidates(client, query, "D", "test")
        self.assertEqual(len(candidates), 1500)
        self.assertTrue(all(call.kwargs["body"]["size"] == 500 for call in client.search.call_args_list[:4]))
        self.assertEqual(client.search.call_args.kwargs["body"]["size"], 1500)
        expected = sum(ranking.WEIGHTS[s] for s in ("semantic", "temporal", "spatial")) / sum(ranking.WEIGHTS.values())
        self.assertAlmostEqual(ranking.rank_candidates(candidates, vector, "D", query=query)[0]["score"], expected)

    @unittest.skipUnless(GAZETTEER.is_file(), "GeoNames cache required")
    @patch.object(ranking, "embed_query", return_value=VECTOR)
    def test_required_queries_with_real_analyzer_and_mocked_es(self, embed):
        for number, query in enumerate(QUERIES, 1):
            for variant in "ABCD":
                with self.subTest(query=number, variant=variant):
                    client = Mock()
                    client.search.return_value = response(article_hit(1, 1, VECTOR))
                    embed.reset_mock()
                    result = ranking.search(query, variant, 10, client=client)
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
                    self.assertEqual([stream(call.kwargs["body"]) for call in client.search.call_args_list], expected)
                    self.assertEqual(embed.called, "semantic" in expected)
                    self.assertEqual(result["total"], int(bool(expected)))
                    self.assertEqual(bool(result["warnings"]), not expected)


@unittest.skipUnless(os.getenv("IR_TEST_REAL_RETRIEVAL") == "1", "live Elasticsearch retrieval test is opt-in")
class LiveHybridTests(unittest.TestCase):
    """Use an isolated real index to exercise date/place retrieval and ranking changes."""
    def test_real_streams_and_ranking_change(self):
        root = Path(__file__).resolve().parents[1]
        load_dotenv(root / ".env")
        client = Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"), request_timeout=30, max_retries=0)
        self.addCleanup(client.close)
        self.assertEqual(client.info()["version"]["number"], "8.19.26")
        index = "scrumir-18-test-" + uuid4().hex
        client.indices.create(index=index, **json.loads((root / "src/indexing/mapping.json").read_text(encoding="utf-8")))
        self.addCleanup(client.indices.delete, index=index)
        query = {"text": "cocoa", "time": "15 June 1987", "place": "London"}
        london = {"lat": 51.50853, "lon": -.12574}
        articles = [
            {"id": "1", "title": "COCOA", "content": "market", "date": "1987-03-01T00:00:00", "geopoint": POINT},
            {"id": "2", "title": "COCOA MARKET", "content": "market", "date": "1987-06-15T23:59:59", "geopoint": london},
            {"id": "3", "title": "CHOCOLATE", "content": "harvest", "date": "1987-06-16T00:00:00", "geopoint": london},
            {"id": "4", "title": "", "content": ""},
        ]
        vectors, _ = embed_articles(articles)
        for article, vector in zip(articles, vectors):
            if vector is not None:
                article["content_vector"] = vector
            client.index(index=index, id=article["id"], document=article)
        client.indices.refresh(index=index)
        normalized = ranking.analyze_query(query)
        temporal = client.search(index=index, body=build_temporal_query(normalized["time_range"]))["hits"]["hits"]
        self.assertEqual([h["_id"] for h in temporal], ["2", "3", "1"])
        spatial = client.search(index=index, body=build_spatial_query(normalized["place_location"]))["hits"]["hits"]
        self.assertEqual([h["_id"] for h in spatial], ["3", "2", "1"])
        self.assertEqual(ranking.search(query, "A", 10, client=client, index_name=index)["results"][0]["id"], "1")
        for variant in "CD":
            result = ranking.search(query, variant, 10, client=client, index_name=index)
            self.assertEqual(result["results"][0]["id"], "2")
            self.assertEqual(result["total"], 3)
            q5 = ranking.search({"time": query["time"], "place": query["place"]}, variant, 10, client=client, index_name=index)
            self.assertEqual(q5["results"][0]["id"], "2")
            self.assertEqual(q5["total"], 3)
