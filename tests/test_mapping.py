"""Integration checks against the local Elasticsearch service."""

import json
import os
from pathlib import Path
import unittest
from uuid import uuid4

from dotenv import load_dotenv
from elasticsearch import BadRequestError, Elasticsearch

from tests.elasticsearch_smoke import EXPECTED_VERSION

ROOT = Path(__file__).resolve().parents[1]
HANDOUT = "Showers continued throughout the week in <b>Bahia</b>"


class MappingTests(unittest.TestCase):
    """Verify live mappings and analyzers using an isolated index, including the handout tokens."""
    @classmethod
    def setUpClass(cls):
        load_dotenv(ROOT / ".env")
        cls.client = Elasticsearch(os.environ["ELASTICSEARCH_URL"])
        cls.addClassCleanup(cls.client.close)
        version = cls.client.info()["version"]["number"]
        if version != EXPECTED_VERSION:
            raise RuntimeError(f"Expected Elasticsearch {EXPECTED_VERSION}, got {version}")

        definition = json.loads((ROOT / "src/indexing/mapping.json").read_text(encoding="utf-8"))
        cls.index = f"scrumir-12-test-{uuid4().hex}"
        cls.client.indices.create(index=cls.index, **definition)
        cls.addClassCleanup(cls.client.indices.delete, index=cls.index)
        cls.mapping = cls.client.indices.get_mapping(index=cls.index)[cls.index]["mappings"]
        cls.fields = cls.mapping["properties"]

    def tokens(self, text, **selector):
        response = self.client.indices.analyze(index=self.index, text=text, **selector)
        return [item["token"] for item in response["tokens"]]

    def test_field_types(self):
        def types(fields):
            return {name: spec["type"] for name, spec in fields.items()}

        self.assertEqual(self.mapping["dynamic"], "strict")
        self.assertEqual(types(self.fields), {
            "id": "keyword", "title": "text", "content": "text", "date": "date",
            "dateline": "text", "places": "keyword", "topics": "keyword",
            "authors": "nested", "temporal_expressions": "nested", "georeferences": "nested",
            "geopoint": "geo_point", "geopoint_source": "keyword", "content_vector": "dense_vector",
        })
        self.assertEqual(types(self.fields["title"]["fields"]), {
            "keyword": "keyword", "autocomplete": "text",
        })
        self.assertEqual(types(self.fields["authors"]["properties"]), {
            "first_name": "keyword", "last_name": "keyword", "email": "keyword",
        })
        temporal = self.fields["temporal_expressions"]["properties"]
        self.assertEqual(types(temporal), {
            "text": "text", "value": "date", "start": "date", "end": "date",
        })
        self.assertEqual(temporal["value"]["format"], "strict_date_optional_time")
        self.assertEqual(self.fields["date"]["format"], "yyyy-MM-dd'T'HH:mm:ss")
        geo = self.fields["georeferences"]["properties"]
        self.assertEqual(types(geo), {"text": "keyword", "location": "geo_point", "country": "keyword"})
        self.assertEqual(geo["text"]["fields"]["analyzed"]["type"], "text")
        vector = self.fields["content_vector"]
        self.assertEqual(vector["dims"], 384)
        self.assertEqual(vector["similarity"], "cosine")

    def test_handout(self):
        self.assertEqual(self.tokens(HANDOUT, field="content"),
                         ["shower", "continu", "throughout", "week", "bahia"])

    def test_content_filters(self):
        self.assertEqual(self.tokens("<strong>OIL</strong> and XY 12", field="content"), ["oil"])

    def test_english_title(self):
        self.assertEqual(self.fields["title"]["analyzer"], "english")
        self.assertEqual(self.tokens("The Markets", field="title"), ["market"])

    def test_prefix_lengths(self):
        word = "abcdefghijklmnop"
        self.assertEqual(self.tokens("AB " + word.upper(), field="title.autocomplete"),
                         [word[:size] for size in range(3, 16)])

    def test_search_analysis(self):
        analyzer = self.fields["title"]["fields"]["autocomplete"]["search_analyzer"]
        self.assertEqual(self.tokens("OPEC Oil", analyzer=analyzer), ["opec", "oil"])

    def test_keywords(self):
        for field in ("title.keyword", "places", "topics", "georeferences.text"):
            with self.subTest(field=field):
                self.assertEqual(self.tokens("New York", field=field), ["New York"])

    def test_article_fixtures(self):
        for name in ("article_parsed.json", "article_enriched.json"):
            with self.subTest(name=name):
                article = json.loads((ROOT / "tests/fixtures" / name).read_text(encoding="utf-8"))
                # Both fixtures describe Reuters article 1.
                result = self.client.index(index=self.index, id=article["id"], document=article)
                self.assertEqual(result["_id"], article["id"])

    def test_nested_dates_coordinates_and_vector(self):
        point = {"lat": -12.29, "lon": -41.7}
        article = {
            "id": "2", "date": "1987-02-26T15:01:01",
            "authors": [{"first_name": "A", "last_name": "Example", "email": None}],
            "temporal_expressions": [
                {"text": "last year", "value": "1986", "start": "1986-01-01", "end": "1986-12-31"},
                {"text": "February", "value": "1987-02", "start": "1987-02-01", "end": "1987-02-28"},
                {"text": "Feb 22", "value": "1987-02-22", "start": "1987-02-22", "end": "1987-02-22"},
            ],
            "georeferences": [{"text": "Bahia", "location": point, "country": "brazil"}],
            "geopoint": point, "geopoint_source": "body",
            "content_vector": [1.0] + [0.0] * 383,
        }
        result = self.client.index(index=self.index, id=article["id"], document=article)
        self.assertEqual(result["result"], "created")

    def test_wrong_vector_size(self):
        with self.assertRaises(BadRequestError) as error:
            self.client.index(index=self.index, id="3", document={"content_vector": [1.0] * 383})
        self.assertIn("dimension", str(error.exception.body))
