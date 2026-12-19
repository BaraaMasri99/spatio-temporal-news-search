"""Tests for src.extraction.geocoder and src.extraction.geographical (SCRUMIR-10).

Run from the repository root:  python -m unittest tests.test_geographical -v

The geocoder tests need the GeoNames extract (python -m src.extraction.geocoder)
and the extraction tests need en_core_web_lg; they are skipped without them.
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.extraction import geocoder
from src.extraction.geocoder import geocode_place, geocode_query_place, normalize_name
from src.extraction.geographical import (
    dateline_city, extract_georeferences, extract_places, extract_places_batch, geocode_dateline, georeference)

HAS_GAZETTEER = geocoder.GAZETTEER.exists()
HAS_MODEL = importlib.util.find_spec("en_core_web_lg") is not None
ARTICLE = json.loads(Path("tests/fixtures/article_parsed.json").read_text(encoding="utf-8"))


class NameTests(unittest.TestCase):
    """Check normalization and dateline parsing without running NER."""
    def test_normalize_name(self):
        for name, key in (("the U.S.", "us"), ("São Paulo", "sao paulo"), ("Brazil's", "brazil"),
                          ("ST. LOUIS", "st louis"), ("", "")):
            with self.subTest(name):
                self.assertEqual(normalize_name(name), key)

    def test_dateline_city(self):
        for dateline, city in (("SALVADOR, Feb 26", "Salvador"), ("ENCINO, Calif., March 3", "Encino, Calif."),
                               ("ST. LOUIS, April 1", "ST. LOUIS"), ("", "")):
            with self.subTest(dateline):
                self.assertEqual(dateline_city(dateline), city)


@unittest.skipUnless(HAS_GAZETTEER, "GeoNames extract not built")
class GeocoderTestCase(unittest.TestCase):
    """Uses an empty lookup cache in a temporary folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache_path = Path(folder.name) / "cache.jsonl"
        patcher = mock.patch.object(geocoder, "LOOKUP_CACHE", self.cache_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        geocoder._cache.cache_clear()
        self.addCleanup(geocoder._cache.cache_clear)

    def check(self, found, country, lat, lon):
        self.assertIsNotNone(found)
        self.assertEqual(found["country"], country)
        self.assertAlmostEqual(found["lat"], lat, delta=1)
        self.assertAlmostEqual(found["lon"], lon, delta=1)


class AmbiguityTests(GeocoderTestCase):
    """Exercise the gazetteer's context, qualifiers and historical labels."""
    def test_salvador(self):
        self.check(geocode_place("SALVADOR", {"places": ["Bahia", "New York", "U.S."]}), "brazil", -12.98, -38.50)
        self.check(geocode_place("Salvador", {"dateline": "San Salvador", "places": ["El Salvador"]}),
                   "el salvador", 13.8, -88.9)
        self.check(geocode_place("El Salvador", {}), "el salvador", 13.8, -88.9)

    def test_georgia(self):
        state, republic = (32.75, -83.5), (42.0, 43.5)
        self.check(geocode_place("Georgia", {"places": ["Atlanta", "U.S."]}), "united states", *state)
        self.check(geocode_place("Georgia", {}), "united states", *state)
        self.check(geocode_place("Georgia", {"dateline": "Moscow", "places": ["Tbilisi"]}), "soviet union", *republic)

    def test_qualifier_decides(self):
        self.check(geocode_place("Paris", {"text": "a plant in Paris, Texas."}), "united states", 33.7, -95.6)
        self.check(geocode_place("Henderson", {"text": "Henderson, Nev., said"}), "united states", 36.0, -115.0)
        self.check(geocode_place("Cambridge", {"text": "in Cambridge, Mass."}), "united states", 42.4, -71.1)
        self.check(geocode_place("New York", {"text": "in New York, N.Y."}), "united states", 40.7, -74.0)
        self.assertIsNone(geocode_place("Houston", {"text": "Houston, Nev."}))

    def test_mentioning_the_us_does_not_move_world_cities(self):
        context = {"places": ["U.S.", "Texas", "Ohio"]}
        self.check(geocode_place("Paris", context), "france", 48.9, 2.3)
        self.check(geocode_place("Venice", context), "italy", 45.4, 12.3)
        self.check(geocode_place("Vancouver", {"dateline": "New York", "places": ["U.S."]}), "canada", 49.2, -123.1)

    def test_small_town_needs_evidence(self):
        self.assertIsNone(geocode_place("Encino", {}))
        self.assertIsNone(geocode_place("Magma", {"places": ["U.S."]}))

    def test_names_of_1987(self):
        self.check(geocode_place("Soviet Union", {}), "soviet union", 60, 90)
        self.check(geocode_place("Leningrad", {}), "soviet union", 59.9, 30.3)
        self.check(geocode_place("Bonn", {}), "west germany", 50.7, 7.1)
        self.check(geocode_place("Peking", {}), "china", 39.9, 116.4)

    def test_not_places(self):
        for name in ("", "West", "White House", "BB", "1987", "Yeutter"):
            with self.subTest(name):
                self.assertIsNone(geocode_place(name, {}))


class QueryTests(GeocoderTestCase):
    """Check the course place examples, qualifiers and unresolved places."""
    def test_required_queries(self):
        self.check(geocode_query_place("Brazil"), "brazil", -10, -55)            # Q1
        self.check(geocode_query_place("Persian Gulf"), None, 27, 51)            # Q2
        self.check(geocode_query_place("Tokyo"), "japan", 35.7, 139.7)           # Q3
        self.check(geocode_query_place("London"), "united kingdom", 51.5, -0.1)  # Q5

    def test_spelling_and_qualifier(self):
        self.check(geocode_query_place(" the  persian gulf "), None, 27, 51)
        self.check(geocode_query_place("paris, texas"), "united states", 33.7, -95.6)
        self.check(geocode_query_place("Encino, Calif."), "united states", 34.2, -118.5)

    def test_unresolved(self):
        for place in ("", "  ", ",", "nowhereville"):
            with self.subTest(place):
                self.assertIsNone(geocode_query_place(place))


class CacheTests(GeocoderTestCase):
    """Check cache persistence, context-sensitive reuse and invalidation."""
    def entries(self):
        return [json.loads(line) for line in self.cache_path.read_text(encoding="utf-8").splitlines()[1:]]

    def test_decisions_are_reused_by_name_and_context(self):
        first = geocode_place("Birmingham", {})
        second = geocode_place("Birmingham", {"places": ["Alabama"]})
        self.assertEqual((first["country"], second["country"]), ("united kingdom", "united states"))
        self.assertEqual(len(self.entries()), 2)
        geocoder._cache.cache_clear()  # as in a new process
        with mock.patch.object(geocoder, "_choose", side_effect=AssertionError("not cached")):
            self.assertEqual(geocode_place("Birmingham", {}), first)

    def test_unresolved_names_are_recorded(self):
        geocode_place("Yeutter", {})
        self.assertEqual([(e["name"], e["status"]) for e in self.entries()], [("yeutter", "unresolved")])

    def test_cache_from_other_rules_is_dropped(self):
        geocode_place("Birmingham", {})
        geocoder._cache.cache_clear()
        with mock.patch.object(geocoder, "RULES_VERSION", -1):
            self.assertEqual(geocoder._cache(), {})


class ArticleTests(GeocoderTestCase):
    """Verify georeference shapes, repeated mentions, dateline lookup and label isolation."""
    def test_georeference_shape_and_repeated_mentions(self):
        found = georeference(ARTICLE, ["Bahia", "Yeutter", "Bahia"])
        self.assertEqual([g["text"] for g in found], ["Bahia", "Bahia"])
        self.assertEqual(set(found[0]), {"text", "location", "country"})
        self.check({**found[0]["location"], "country": found[0]["country"]}, "brazil", -12.3, -41.7)

    def test_dateline(self):
        self.check(geocode_dateline(ARTICLE, ["Bahia"]), "brazil", -12.98, -38.50)
        self.check(geocode_dateline({"dateline": "BEVERLY HILLS, Calif., March 3"}), "united states", 34.1, -118.4)
        self.assertIsNone(geocode_dateline({"dateline": ""}))

    @unittest.skipUnless(HAS_MODEL, "en_core_web_lg not installed")
    def test_reuters_places_are_never_used(self):
        article = {k: v for k, v in ARTICLE.items() if k != "places"}  # would raise KeyError if read
        article["content"] = "Cocoa from Bahia was sold in London and London."
        found = next(extract_georeferences([article]))
        self.assertEqual([g["text"] for g in found], ["Bahia", "London", "London"])


@unittest.skipUnless(HAS_MODEL, "en_core_web_lg not installed")
class ExtractionTests(unittest.TestCase):
    """Check actual NER place detection and batch/single agreement."""
    def test_places(self):
        self.assertEqual(extract_places("Tankers left the Persian Gulf for Japan and West Germany."),
                         ["Persian Gulf", "Japan", "West Germany"])
        self.assertEqual(extract_places(""), [])

    def test_headline_capitals(self):
        self.assertIn("Canada", extract_places("CANADA MINISTER SETS REVIEW OF ENERGY OPTIONS"))

    def test_batch_equals_single(self):
        texts = ["Oil from Kuwait.", "", "He flew to Tokyo."]
        self.assertEqual(list(extract_places_batch(texts)), [extract_places(t) for t in texts])


if __name__ == "__main__":
    unittest.main()
