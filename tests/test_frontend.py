"""SCRUMIR-21: the API serves the static page, and the page uses only the four contract routes."""

import json
import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from src.api import main

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


class FrontendTests(unittest.TestCase):
    """Check static assets, four route references, offline loading and mock response shapes."""
    def setUp(self):
        self.client = self.enterContext(TestClient(main.app))

    def test_page_and_assets_are_served_by_the_api(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers["content-type"])
        for element in ('id="text"', 'id="time"', 'id="place"', 'id="variant"', 'id="results"',
                        'id="map"', 'id="timeline"', 'id="warnings-search"', 'id="warnings-map"',
                        'id="warnings-timeline"'):
            self.assertIn(element, page.text)
        for asset in ("app.js", "style.css", "world_land.js", "mock.js", "mock_data.js"):
            self.assertEqual(self.client.get(f"/{asset}").status_code, 200, asset)

    def test_page_calls_exactly_the_four_routes(self):
        app = (FRONTEND / "app.js").read_text(encoding="utf-8")
        routes = set(re.findall(r'api\(\s*[`"](/[a-z]+)', app))
        self.assertEqual(routes, {"/autocomplete", "/search", "/georeferences", "/timeline"})

    def test_page_works_offline(self):
        # No CDN scripts, tiles or fonts: the demo must not depend on the internet.
        for path in FRONTEND.iterdir():
            if path.suffix in {".html", ".js", ".css"}:
                text = path.read_text(encoding="utf-8")
                for url in re.findall(r"https?://[^\s\"'`)]+", text):
                    self.assertTrue(url.startswith(("http://localhost", "http://www.w3.org/2000/svg",
                                                    "https://www.naturalearthdata.com", "http://mock.local")),
                                    f"{path.name}: {url}")

    def test_mock_data_has_the_contract_shapes(self):
        text = (FRONTEND / "mock_data.js").read_text(encoding="utf-8")
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        self.assertLessEqual(len(data["places"]), 10)
        self.assertEqual(set(data["places"][0]), {"name", "count", "location"})
        self.assertEqual(set(data["buckets"][0]), {"date", "count"})
        self.assertEqual(set(data["articles"][0]), {"id", "title", "date", "snippet", "geopoint"})
        self.assertEqual(data["buckets"][0]["date"], "1987-02-26")
        self.assertEqual(data["buckets"][-1]["date"], "1987-10-20")


if __name__ == "__main__":
    unittest.main()
