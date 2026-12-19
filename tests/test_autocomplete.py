"""Controlled client checks and read-only tests on the indexed Reuters corpus."""

import unittest
from unittest.mock import patch

from elasticsearch import ConnectionError

from src.retrieval.autocomplete import autocomplete


def response(*titles):
    """Build an Elasticsearch-style hit response for controlled title tests."""
    return {"hits": {"hits": [{"_source": {"title": title}} for title in titles]}}


class AutocompleteTests(unittest.TestCase):
    """Verify short input, exact/fuzzy requests, distinct titles and failures."""
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"ELASTICSEARCH_URL": "http://127.0.0.1:9200"}))
        self.factory = self.enterContext(patch("src.retrieval.autocomplete.Elasticsearch"))
        self.search = self.factory.return_value.__enter__.return_value.search

    def test_short_input_never_opens_client(self):
        for prefix in ("", "   ", "c", "co", "  co\t"):
            self.assertEqual(autocomplete(prefix), [])
        self.factory.assert_not_called()

    def test_exact_match_prevents_fuzzy_results(self):
        self.search.side_effect = [response("Cocoa Review"), response("Coca Cola")]
        self.assertEqual(autocomplete("  Cocoa  "), ["Cocoa Review"])
        self.search.assert_called_once()
        request = self.search.call_args.kwargs
        self.assertEqual(request["query"]["match"]["title.autocomplete"],
                         {"query": "Cocoa", "operator": "and"})
        self.assertEqual(request["collapse"], {"field": "title.keyword"})
        self.assertEqual(request["size"], 10)
        self.factory.return_value.__exit__.assert_called_once()

    def test_fuzzy_retry_after_miss(self):
        self.search.side_effect = [response(), response("BAHIA COCOA REVIEW")]
        self.assertEqual(autocomplete("cocao"), ["BAHIA COCOA REVIEW"])
        match = self.search.call_args.kwargs["query"]["match"]["title.autocomplete"]
        self.assertEqual(match["fuzziness"], "AUTO")
        self.assertEqual(match["operator"], "and")
        self.assertTrue(match["fuzzy_transpositions"])

    def test_original_text_distinct_nonempty_and_limited(self):
        titles = [f"Oil <ABC> Report {i}" for i in range(12)]
        self.search.return_value = response("", " ", titles[0], *titles)
        self.assertEqual(autocomplete("oil"), titles[:10])

    def test_no_matches(self):
        self.search.return_value = response()
        self.assertEqual(autocomplete("zzzzzzzzzz"), [])
        self.assertEqual(self.search.call_count, 2)

    def test_failures_propagate(self):
        self.search.side_effect = ConnectionError("offline")
        with self.assertRaises(ConnectionError):
            autocomplete("cocoa")
        self.search.side_effect = [response(), RuntimeError("query failed")]
        with self.assertRaisesRegex(RuntimeError, "query failed"):
            autocomplete("cocao")
        self.search.side_effect = None
        self.search.return_value = {"timed_out": True}
        with self.assertRaises(TimeoutError):
            autocomplete("oil")


class ReutersAutocompleteTests(unittest.TestCase):
    """Check the required prefix and typo examples on the actual corpus."""
    def test_partial_and_case(self):
        titles = autocomplete("coc")
        self.assertIn("BAHIA COCOA REVIEW", titles)
        self.assertEqual(autocomplete("  COC "), titles)

    def test_cocoa_and_transposition(self):
        titles = autocomplete("cocoa")
        self.assertIn("BAHIA COCOA REVIEW", titles)
        self.assertTrue(all("COCOA" in title.upper() for title in titles))
        self.assertEqual(autocomplete("cocao"), titles)

    def test_both_words_required(self):
        titles = autocomplete("opec oil")
        self.assertTrue(titles)
        for title in titles:
            self.assertIn("OPEC", title.upper())
            self.assertIn("OIL", title.upper())

    def test_distinct_and_limited(self):
        for query in ("coc", "cocoa", "cocao", "opec oil", "oil"):
            with self.subTest(query=query):
                titles = autocomplete(query)
                self.assertLessEqual(len(titles), 10)
                self.assertEqual(len(set(titles)), len(titles))
                self.assertTrue(all(title.strip() for title in titles))

    def test_unknown_prefix(self):
        self.assertEqual(autocomplete("zzzzzzzzzzzzzz"), [])
