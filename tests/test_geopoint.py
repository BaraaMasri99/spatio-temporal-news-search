"""Controlled selection tests and separate offline GeoNames integration tests."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.extraction import geocoder
from src.extraction.geographical import extract_georeferences, georeference
from src.indexing.geopoint import select_geopoint


def mention(text, lat, lon):
    """Create a minimal georeference fixture for representative-point selection."""
    return {"text": text, "location": {"lat": lat, "lon": lon}, "country": None}


class SelectionTests(unittest.TestCase):
    """Exercise fallback order and invalid coordinates with controlled extraction results."""
    @patch("src.indexing.geopoint.geocode_dateline")
    @patch("src.indexing.geopoint.extract_places")
    def test_dateline_wins_without_reuters_context(self, extract, resolve):
        resolve.return_value = {"lat": 0, "lon": -7, "country": "example"}
        article = {"dateline": "Town, Feb 26", "content": "A A",
                   "georeferences": [mention("A", 2, 3)] * 2}
        for labels in (["usa"], ["el-salvador"]):
            article["places"] = labels
            self.assertEqual(select_geopoint(article), ({"lat": 0, "lon": -7}, "dateline"))
            resolve.assert_called_with({"dateline": "Town, Feb 26"}, ["A", "A"])
        extract.assert_not_called()

    @patch("src.indexing.geopoint.geocode_dateline", return_value=None)
    @patch("src.indexing.geopoint.extract_places", return_value=["A", "B", "B alias"])
    @patch("src.indexing.geopoint.georeference")
    def test_title_cannot_outvote_body_after_unresolved_dateline(self, geocode, extract, resolve):
        title = mention("C", 5, 6)
        body = [mention("A", 1, 2), mention("B", 3, 4), mention("B alias", 3, 4)]
        geocode.return_value = body + [title]
        context = {"dateline": "Unknown", "title": "C C C A A", "content": "A B B alias"}
        article = {**context, "georeferences": [title] * 3 + [body[0]] * 2 + body, "places": ["usa"]}
        before = deepcopy(article)
        point, source = select_geopoint(article)
        self.assertEqual((point, source), ({"lat": 3, "lon": 4}, "body"))
        extract.assert_called_once_with(context["content"])
        geocode.assert_called_once_with(context, ["A", "B", "B alias", "C"])
        self.assertIsNot(point, body[1]["location"])
        self.assertEqual(article, before)

    @patch("src.indexing.geopoint.extract_places")
    @patch("src.indexing.geopoint._country_point", return_value={"lat": 10, "lon": 20})
    def test_title_without_body(self, country, extract):
        article = {"title": "London", "content": "", "georeferences": [mention("London", 51, 0)]}
        self.assertEqual(select_geopoint(article), (None, None))
        article.update(content="  ", places=["usa"])
        self.assertEqual(select_geopoint(article), (country.return_value, "places_centroid"))
        extract.assert_not_called()

    @patch("src.indexing.geopoint._body_mentions")
    def test_first_mention_breaks_ties_regardless_of_labels(self, body):
        refs = [mention("Z", 4, 5), mention("A", 1, 2)] * 2
        body.return_value = refs
        for labels in ([], ["brazil"], ["usa"]):
            article = {"content": "Z A Z A", "georeferences": refs, "places": labels}
            self.assertEqual(select_geopoint(article), ({"lat": 4, "lon": 5}, "body"))

    @patch("src.indexing.geopoint.geocode_dateline", return_value={"lat": 91, "lon": 0})
    @patch("src.indexing.geopoint._body_mentions")
    def test_invalid_dateline_and_body_then_valid_zero(self, body, resolve):
        refs = [mention("bad", 0, 181), mention("valid", 0, 0)]
        body.return_value = refs
        self.assertEqual(select_geopoint({"dateline": "Town", "content": "bad valid"}),
                         ({"lat": 0, "lon": 0}, "body"))

    def test_missing_or_invalid(self):
        self.assertEqual(select_geopoint({}), (None, None))
        self.assertEqual(select_geopoint({"dateline": "", "georeferences": [], "places": []}),
                         (None, None))
        for lat, lon in [(None, 1), (False, 1), ("1", 2), (float("nan"), 0),
                         (-91, 0), (0, -181), (0, float("inf"))]:
            with self.subTest(lat=lat, lon=lon):
                with patch("src.indexing.geopoint._body_mentions", return_value=[mention("bad", lat, lon)]):
                    self.assertEqual(select_geopoint({"content": "bad"}), (None, None))

    @patch("src.indexing.geopoint._country_point")
    def test_first_label_only(self, country):
        country.return_value = {"lat": 10, "lon": 20}
        article = {"places": ["first", "second"], "georeferences": []}
        self.assertEqual(select_geopoint(article), (country.return_value, "places_centroid"))
        country.assert_called_once_with("first")
        self.assertEqual(article["georeferences"], [])


@unittest.skipUnless(geocoder.GAZETTEER.is_file(), "GeoNames extract not available")
class GeoNamesTests(unittest.TestCase):
    """Verify real dateline/body disambiguation and country-only fallback."""
    def test_real_body_frequency_excludes_title(self):
        article = {"title": "London leads. London rises. London wins.", "dateline": "",
                   "content": "London fell. Tokyo rallied. Tokyo gained.", "places": ["usa"]}
        article["georeferences"] = next(extract_georeferences([article]))
        before = deepcopy(article)
        names = [ref["text"] for ref in article["georeferences"]]
        self.assertGreater(names.count("London"), names.count("Tokyo"))
        tokyo = next(ref for ref in article["georeferences"] if ref["text"] == "Tokyo")
        self.assertEqual(select_geopoint(article), (tokyo["location"], "body"))
        self.assertEqual(article, before)

    def test_salvador_with_real_bahia_context(self):
        article = json.loads(Path("tests/fixtures/article_parsed.json").read_text(encoding="utf-8"))
        self.assertEqual(article["places"][0], "el-salvador")
        article["georeferences"] = georeference(article, ["Bahia"])
        self.assertEqual(article["georeferences"][0]["country"], "brazil")
        point, source = select_geopoint(article)
        self.assertEqual(source, "dateline")
        self.assertAlmostEqual(point["lat"], -12.98, places=1)
        self.assertAlmostEqual(point["lon"], -38.49, places=1)

    def test_country_rows_and_historical_names(self):
        for label, lat, lon in [("usa", 39.76, -98.5), ("el-salvador", 13.83333, -88.91667),
                                ("zaire", -2.5, 23.5), ("burma", 21, 96)]:
            with self.subTest(label=label):
                self.assertEqual(select_geopoint({"places": [label, "brazil"]}),
                                 ({"lat": lat, "lon": lon}, "places_centroid"))

    def test_no_city_or_successor_country_substitution(self):
        for label in ("unknown-country", "new-york", "ussr", "west-germany"):
            with self.subTest(label=label):
                self.assertEqual(select_geopoint({"places": [label, "usa"]}), (None, None))
