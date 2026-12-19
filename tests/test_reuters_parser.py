"""Tests for src.parsing.reuters_parser (SCRUMIR-8).

Run from the repository root:  python -m unittest tests.test_reuters_parser -v
"""

import json
import tempfile
import unittest
from pathlib import Path

from src.parsing.reuters_parser import (
    RAW_DIR,
    new_stats,
    parse_authors,
    parse_date,
    parse_reuters,
)

FIXTURE = Path("tests/fixtures/article_parsed.json")

# Small hand-written SGML with the problems found in the real collection:
# a missing </BODY>, a BRIEF and an UNPROC article, entities, control
# characters, an invalid hour, trailing junk after the time and no PLACES.
MALFORMED_SGML = """<!DOCTYPE lewis SYSTEM "lewis.dtd">
<REUTERS TOPICS="YES" NEWID="7">
<DATE> 5-MAR-1987 09:30:00.12&#9;&#9;&#9;C T</DATE>
<TOPICS><D>grain</D><D>wheat</D></TOPICS>
<PLACES><D>usa</D></PLACES>
<TEXT>&#2;
<TITLE>U.S. WHEAT &amp; CORN &lt;ADM> REPORT</TITLE>
<AUTHOR>    BY TED D'AFFLISIO AND Jane Arraf, Reuters</AUTHOR>
<DATELINE>    CHICAGO, March 5 - </DATELINE><BODY>Wheat rose &lt;ADM> said
today in Chicago.
    Second paragraph.
 Reuter
&#3;</TEXT>
</REUTERS>
<REUTERS TOPICS="NO" NEWID="8">
<DATE>31-MAR-1987 605:12:19.12</DATE>
<TOPICS></TOPICS>
<PLACES></PLACES>
<TEXT TYPE="BRIEF">&#2;
******<TITLE>FED SETS REPO
</TITLE>Blah blah blah.
&#3;

</TEXT>
</REUTERS>
<REUTERS TOPICS="NO" NEWID="9">
<DATE>26-FEB-1987 16:00:00.00</DATE>
<TOPICS></TOPICS>
<PLACES></PLACES>
<TEXT TYPE="UNPROC">&#2;
FEDERAL RESERVE WEEKLY REPORT
 Net free reserves.....644 vs.....1,337
 Reuter
&#3;</TEXT>
</REUTERS>
"""


def parse_text(sgml: str) -> tuple[list[dict], dict]:
    """Parse a small SGML fixture using the production parser."""
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "reut2-000.sgm").write_bytes(sgml.encode("latin-1"))
        stats = new_stats()
        return list(parse_reuters(Path(tmp), stats)), stats


class MalformedInputTests(unittest.TestCase):
    """Exercise tolerant SGML, entity cleanup, BRIEF/UNPROC and missing fields."""
    @classmethod
    def setUpClass(cls):
        cls.articles, cls.stats = parse_text(MALFORMED_SGML)
        cls.normal, cls.brief, cls.unproc = cls.articles

    def test_article_shape(self):
        keys = {"id", "title", "content", "date", "dateline", "places", "topics", "authors"}
        for article in self.articles:
            self.assertEqual(set(article), keys)
            self.assertIsInstance(article["id"], str)

    def test_normal_article(self):
        a = self.normal
        self.assertEqual(a["id"], "7")
        self.assertEqual(a["title"], "U.S. WHEAT & CORN <ADM> REPORT")
        self.assertEqual(a["dateline"], "CHICAGO, March 5")
        self.assertEqual(a["date"], "1987-03-05T09:30:00")
        self.assertEqual(a["places"], ["usa"])
        self.assertEqual(a["topics"], ["grain", "wheat"])

    def test_missing_body_close_tag_and_cleanup(self):
        # No </BODY>: content stops at </TEXT>; the Reuter sign-off and
        # control characters are removed; paragraphs are joined lines.
        self.assertEqual(self.normal["content"], "Wheat rose <ADM> said today in Chicago.\nSecond paragraph.")

    def test_authors_without_invented_email(self):
        self.assertEqual(self.normal["authors"], [
            {"first_name": "Ted", "last_name": "D'Afflisio", "email": None},
            {"first_name": "Jane", "last_name": "Arraf", "email": None},
        ])

    def test_brief(self):
        self.assertEqual(self.brief["title"], "FED SETS REPO")
        self.assertEqual(self.brief["content"], "")  # placeholder "Blah blah blah." dropped
        self.assertEqual(self.brief["places"], [])
        self.assertEqual(self.brief["authors"], [])

    def test_unproc(self):
        self.assertEqual(self.unproc["title"], "")
        self.assertEqual(self.unproc["content"], "FEDERAL RESERVE WEEKLY REPORT\nNet free reserves.....644 vs.....1,337")

    def test_invalid_time_is_reported(self):
        self.assertEqual(self.brief["date"], "1987-03-31T00:00:00")
        self.assertEqual([p["id"] for p in self.stats["date_problems"]], ["8"])

    def test_counts(self):
        s = self.stats
        self.assertEqual(s["articles"], 3)
        self.assertEqual(s["text_types"], {"NORM": 1, "BRIEF": 1, "UNPROC": 1})
        self.assertEqual((s["missing_title"], s["missing_content"], s["missing_dateline"]), (1, 1, 2))


class HelperTests(unittest.TestCase):
    """Check date and author normalization independently."""
    def test_parse_date(self):
        self.assertEqual(parse_date("26-FEB-1987 15:01:01.79"), ("1987-02-26T15:01:01", None))
        self.assertEqual(parse_date(" 9-APR-1987 00:00:00.00    # date added by S Finch as guesswork ")[0],
                         "1987-04-09T00:00:00")
        self.assertEqual(parse_date(None), ("", "missing"))

    def test_author_variants(self):
        self.assertEqual(parse_authors("    By Brad Schade Reuters")[0]["last_name"], "Schade")
        self.assertEqual(parse_authors("    By Cal Mankowski, Reutersd")[0]["last_name"], "Mankowski")
        self.assertEqual(parse_authors("    By Colin Brinsden, Reuters.")[0]["first_name"], "Colin")
        self.assertEqual(parse_authors("    By Ian MacKenzie")[0]["last_name"], "MacKenzie")
        self.assertEqual(parse_authors(None), [])


@unittest.skipUnless(RAW_DIR.is_dir(), "Reuters collection not present")
class FullCollectionTests(unittest.TestCase):
    """Verify actual corpus count, IDs, article types and the handout fixture."""
    @classmethod
    def setUpClass(cls):
        cls.stats = new_stats()
        cls.articles = list(parse_reuters(RAW_DIR, cls.stats))

    def test_count_and_ids(self):
        self.assertEqual(self.stats["files"], 22)
        self.assertEqual(len(self.articles), 21578)
        self.assertEqual(len({a["id"] for a in self.articles}), 21578)

    def test_text_types_and_dates(self):
        self.assertEqual(self.stats["text_types"], {"NORM": 19043, "BRIEF": 1798, "UNPROC": 737})
        self.assertEqual(self.stats["missing_date"], 0)
        dates = sorted(a["date"] for a in self.articles)
        self.assertTrue(dates[0].startswith("1987-02-26"))
        self.assertTrue(dates[-1].startswith("1987-10-20"))

    def test_fixture_article_1(self):
        expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
        actual = next(a for a in self.articles if a["id"] == "1")
        for key in ("id", "title", "date", "dateline", "places", "topics", "authors"):
            self.assertEqual(actual[key], expected[key], key)
        # The fixture content is shortened; the real body begins the same way.
        self.assertTrue(actual["content"].startswith("Showers continued throughout the week in the Bahia cocoa zone"))


if __name__ == "__main__":
    unittest.main()
