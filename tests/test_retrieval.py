"""Contract tests for lexical and semantic retrieval, plus a live ES check."""

import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from dotenv import load_dotenv
from elasticsearch import Elasticsearch, ConnectionError

from src.extraction.embeddings import embed_query, embed_articles
from src.retrieval import ranking
from src.retrieval.query_builder import build_search_query, build_semantic_query


VECTOR = [1.0] + [0.0] * 383
ORTHOGONAL = [0.0, 1.0] + [0.0] * 382
DATE = "1987-02-26T15:01:01"
Q5 = {"time": "15 June 1987", "place": "London"}


def hit(article_id, score, vector=None, date=DATE):
    """Build a controlled candidate hit with fields needed by ranking."""
    source = {"id": str(article_id), "title": "COCOA", "content": "  Cocoa news.  ", "date": date}
    if vector is not None:
        source["content_vector"] = vector
    return {"_id": str(article_id), "_score": score, "_source": source}


def response(*hits):
    """Wrap controlled Elasticsearch hits in a search response."""
    return {"hits": {"hits": list(hits)}, "timed_out": False, "_shards": {"failed": 0}}


class RetrievalTests(unittest.TestCase):
    """Check A/B isolation, union rescoring, normalization, limits and warnings."""
    def test_candidate_requests(self):
        query = {"text": "cocoa harvest", "time_range": {"start": "1987-02-01"}, "place_location": {"lat": -10, "lon": -55}}
        for variant in ("A", "B"):
            with self.subTest(variant=variant):
                body = build_search_query(query, variant)
                self.assertEqual(body["query"], {"multi_match": {"query": "cocoa harvest", "fields": ["title^3", "content^1"]}})
                self.assertEqual(body["size"], 500)
                self.assertEqual("content_vector" in body["_source"], variant == "B")
        body = build_semantic_query(VECTOR)
        self.assertEqual(body["knn"], {"field": "content_vector", "query_vector": VECTOR, "k": 500, "num_candidates": 500})
        self.assertEqual(body["size"], 500)
        self.assertNotIn("query", body)

    @patch.object(ranking, "embed_query")
    def test_a_is_lexical_only(self, embed):
        client = Mock()
        client.search.return_value = response(hit(10, 9, VECTOR), hit(2, 1, VECTOR), hit(1, 6))
        result = ranking.search({"text": " cocoa "}, "A", 2, client=client)
        embed.assert_not_called()
        client.search.assert_called_once()
        request = client.search.call_args.kwargs
        self.assertEqual(request["index"], "reuters21578")
        self.assertFalse(request["allow_partial_search_results"])
        self.assertEqual(request["body"]["query"]["multi_match"]["query"], "cocoa")
        self.assertEqual(result["total"], 3)
        self.assertEqual([doc["id"] for doc in result["results"]], ["10", "1"])
        self.assertEqual(result["results"][0], {"id": "10", "title": "COCOA", "date": DATE,
                                               "snippet": "Cocoa news.", "score": 1.0, "geopoint": None})
        self.assertEqual(result["results"][1]["score"], 5 / 8)

    @patch.object(ranking, "embed_query", return_value=VECTOR)
    def test_b_union_and_all_candidate_scores(self, embed):
        # 1 is lexical-only, 2 is in both streams, 3/4 are semantic-only.
        # 3 still has some BM25 score, and 4 has no lexical match.
        client = Mock()
        client.search.side_effect = [
            response(hit(1, 10, ORTHOGONAL), hit(2, 6, VECTOR), hit(5, 2)),
            response(hit(2, 1, VECTOR), hit(3, 1, VECTOR), hit(4, .5, ORTHOGONAL)),
            response(hit(1, 10), hit(2, 6), hit(3, 1), hit(4, 0), hit(5, 2)),
        ]
        result = ranking.search({"text": "cocoa"}, "B", 10, client=client)
        embed.assert_called_once_with("cocoa")
        self.assertEqual(client.search.call_count, 3)
        lexical, semantic, rescore = [call.kwargs["body"] for call in client.search.call_args_list]
        self.assertEqual(lexical["size"], 500)
        self.assertEqual(semantic["knn"]["query_vector"], VECTOR)
        self.assertEqual(semantic["knn"]["k"], 500)
        self.assertNotIn("query", semantic)
        self.assertEqual(set(rescore["query"]["bool"]["filter"]["ids"]["values"]), {"1", "2", "3", "4", "5"})
        self.assertEqual(rescore["query"]["bool"]["should"], [lexical["query"]])
        self.assertEqual(rescore["query"]["bool"]["minimum_should_match"], 0)
        self.assertEqual(rescore["size"], 5)
        self.assertEqual(result["total"], 5)
        bm25, semantic = ranking.WEIGHTS["bm25"], ranking.WEIGHTS["semantic"]
        total_weight = bm25 + semantic
        expected = {"1": (bm25 + .5 * semantic) / total_weight,
                    "2": (.6 * bm25 + semantic) / total_weight,
                    "3": (.1 * bm25 + semantic) / total_weight,
                    "4": .5 * semantic / total_weight,
                    "5": .2 * bm25 / total_weight}
        self.assertEqual([doc["id"] for doc in result["results"]],
                         sorted(expected, key=lambda aid: (-expected[aid], int(aid))))
        for doc in result["results"]:
            self.assertAlmostEqual(doc["score"], expected[doc["id"]])

    @patch.object(ranking, "embed_query", return_value=VECTOR)
    def test_full_candidate_caps_before_result_limit(self, embed):
        client = Mock()
        lexical = [hit(i, 1, VECTOR) for i in range(1, 501)]
        semantic = [hit(i, 1, VECTOR) for i in range(501, 1001)]
        client.search.side_effect = [response(*lexical), response(*semantic), response(*(hit(i, 1) for i in range(1, 1001)))]
        result = ranking.search({"text": "cocoa"}, "B", 1, client=client)
        self.assertEqual(result["total"], 1000)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["id"], "1")

    def test_normalization(self):
        self.assertEqual(ranking.normalize_bm25([]), [])
        self.assertEqual(ranking.normalize_bm25([2, 4, 6]), [0, .5, 1])
        self.assertEqual(ranking.normalize_bm25([3, 3]), [1, 1])
        self.assertEqual(ranking.normalize_bm25([0, 0]), [0, 0])
        self.assertEqual(ranking.semantic_score(VECTOR, VECTOR), 1)
        self.assertEqual(ranking.semantic_score(ORTHOGONAL, VECTOR), .5)
        self.assertEqual(ranking.semantic_score([-x for x in VECTOR], VECTOR), 0)
        self.assertEqual(ranking.semantic_score(None, VECTOR), 0)
        with self.assertRaises(ValueError):
            ranking.semantic_score([1], VECTOR)
        with self.assertRaises(ValueError):
            ranking.semantic_score([0] * 384, VECTOR)

    def test_ties_use_date_then_numeric_id(self):
        hits = [hit(10, 3, VECTOR), hit(2, 3, VECTOR), hit(1, 3, VECTOR, "1987-02-25T00:00:00"),
                hit(20, 3, VECTOR, "1987-02-27T00:00:00")]
        for variant in ("A", "B"):
            result = ranking.rank_candidates({h["_id"]: h for h in hits}, VECTOR, variant)
            self.assertEqual([doc["id"] for doc in result], ["20", "2", "10", "1"])
            self.assertTrue(all(doc["score"] == 1 for doc in result))

    @patch.object(ranking, "embed_query")
    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value={"lat": 51.5, "lon": -.12, "country": "united kingdom"})
    def test_empty_text_and_q5(self, geocode, embed):
        client = Mock()
        for variant in ("A", "B"):
            for query in ({}, {"text": " \t\n"}, Q5):
                result = ranking.search(query, variant, 10, client=client)
                self.assertEqual((result["total"], result["results"]), (0, []))
                self.assertIn(f"Variant {variant} has no usable text", result["warnings"][0])
        client.search.assert_not_called()
        embed.assert_not_called()

    @patch.object(ranking, "embed_query", return_value=VECTOR)
    def test_no_matches_and_semantic_only(self, embed):
        client = Mock()
        client.search.return_value = response()
        self.assertEqual(ranking.search({"text": "unknown"}, "A", 10, client=client),
                         {"total": 0, "results": [], "warnings": []})
        client.search.side_effect = [response(), response(), None]
        self.assertEqual(ranking.search({"text": "unknown"}, "B", 10, client=client)["total"], 0)
        client.search.side_effect = [response(), response(hit(1, 1, VECTOR)), response(hit(1, 0))]
        result = ranking.search({"text": "unknown"}, "B", 10, client=client)
        self.assertAlmostEqual(result["results"][0]["score"],
                               ranking.WEIGHTS["semantic"] / (ranking.WEIGHTS["bm25"] + ranking.WEIGHTS["semantic"]))

    @patch("src.retrieval.query_analyzer.geocode_query_place", return_value=None)
    def test_unresolved_warnings_preserved(self, geocode):
        client = Mock()
        client.search.return_value = response()
        result = ranking.search({"text": "oil", "time": "soon", "place": "1234"}, "A", 10, client=client)
        self.assertEqual(result["warnings"], ["Unresolved time: soon", "Unresolved place: 1234"])
        self.assertEqual(client.search.call_args.kwargs["body"]["query"]["multi_match"]["query"], "oil")

    def test_invalid_inputs_and_backend_errors(self):
        client = Mock()
        for query, variant, limit in (({}, "E", 10), ({}, "A", 0), ({}, "B", 101), ({}, "A", True), ({"text": None}, "A", 10)):
            with self.assertRaises(ValueError):
                ranking.search(query, variant, limit, client=client)
        client.search.assert_not_called()
        client.search.side_effect = ConnectionError("offline")
        with self.assertRaises(ConnectionError):
            ranking.search({"text": "oil"}, "A", 10, client=client)
        client.search.side_effect = None
        for partial in ({"timed_out": True}, {"_shards": {"failed": 1}}):
            client.search.return_value = dict(response(), **partial)
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                ranking.search({"text": "oil"}, "A", 10, client=client)


@unittest.skipUnless(os.getenv("IR_TEST_REAL_EMBEDDINGS") == "1", "real MiniLM test is opt-in")
class RealEmbeddingRetrievalTests(unittest.TestCase):
    """Check real query vectors in retrieval when MiniLM inference is enabled."""
    def test_real_query_embedding_used_for_knn_and_ranking(self):
        client = Mock()
        vector = embed_query("oil prices")
        client.search.side_effect = [response(), response(hit(1, 1, vector)), response(hit(1, 0))]
        result = ranking.search({"text": "oil prices"}, "B", 10, client=client)
        sent = client.search.call_args_list[1].kwargs["body"]["knn"]["query_vector"]
        self.assertEqual(len(sent), 384)
        self.assertAlmostEqual(ranking.semantic_score(vector, sent), 1, places=6)
        self.assertAlmostEqual(result["results"][0]["score"],
                               ranking.WEIGHTS["semantic"] / (ranking.WEIGHTS["bm25"] + ranking.WEIGHTS["semantic"]), places=6)


@unittest.skipUnless(os.getenv("IR_TEST_REAL_RETRIEVAL") == "1", "live Elasticsearch retrieval test is opt-in")
class LiveRetrievalTests(unittest.TestCase):
    """Exercise A/B retrieval against an isolated real Elasticsearch index."""
    def test_actual_mapping_and_minilm(self):
        root = Path(__file__).resolve().parents[1]
        load_dotenv(root / ".env")
        client = Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"), request_timeout=30, max_retries=0)
        self.addCleanup(client.close)
        self.assertEqual(client.info()["version"]["number"], "8.19.26")
        index = "scrumir-17-test-" + uuid4().hex
        mapping = json.loads((root / "src/indexing/mapping.json").read_text(encoding="utf-8"))
        client.indices.create(index=index, **mapping)
        self.addCleanup(client.indices.delete, index=index)
        articles = [
            {"id": "1", "title": "COCOA", "content": "market", "date": DATE},
            {"id": "2", "title": "MARKET", "content": "cocoa", "date": DATE},
            {"id": "3", "title": "CHOCOLATE", "content": "bean harvest", "date": DATE},
            {"id": "4", "title": "", "content": "", "date": DATE},
        ]
        vectors, _ = embed_articles(articles)
        for article, vector in zip(articles, vectors):
            if vector is not None:
                article["content_vector"] = vector
            client.index(index=index, id=article["id"], document=article)
        client.indices.refresh(index=index)
        a = ranking.search({"text": "cocoa"}, "A", 10, client=client, index_name=index)
        self.assertEqual([doc["id"] for doc in a["results"]], ["1", "2"])
        b = ranking.search({"text": "cocoa"}, "B", 10, client=client, index_name=index)
        self.assertEqual(b["total"], 3)
        self.assertEqual({doc["id"] for doc in b["results"]}, {"1", "2", "3"})
        self.assertTrue(all(0 <= doc["score"] <= 1 for doc in b["results"]))
        self.assertEqual(b, ranking.search({"text": "cocoa"}, "B", 10, client=client, index_name=index))
