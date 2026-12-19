"""Controlled indexing checks and a small real, isolated rebuild."""

from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from itertools import islice
import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from src.indexing import indexer as ix


class IndexerTests(unittest.TestCase):
    """Exercise safety checks, alignment, counts and failure logging with controlled clients."""
    def test_batch_limits(self):
        for size in (500, 1000, 2000):
            self.assertEqual([len(b) for b in ix._batches(range(2 * size + 1), size)], [size, size, 1])
        for size in (499, 2001):
            with self.assertRaises(ValueError):
                list(ix._batches([], size))

    def test_unsafe_target(self):
        for name in ("*", "_all", "reuters*", "other", "reuters21578,other", ""):
            with self.assertRaises(ValueError):
                ix.build_index(ix.RAW_DIR, name)
        with patch.dict("os.environ", {"ELASTICSEARCH_URL": "http://remote:9200"}):
            with self.assertRaises(ValueError):
                ix._client()

    def test_wrong_version_stops_before_deletion(self):
        client = Mock()
        client.info.return_value = {"version": {"number": "9.0.0"}}
        with self.assertRaises(RuntimeError):
            ix._recreate(client, ix.INDEX, {})
        client.indices.delete.assert_not_called()
        client.indices.create.assert_not_called()

    @patch.object(ix, "_check_server")
    def test_deletion_guard(self, check):
        client = Mock()
        for existing in ({"other": {}}, {ix.INDEX: {"aliases": {"other": {}}}}):
            client.indices.get.return_value = existing
            with self.assertRaises(ValueError):
                ix._recreate(client, ix.INDEX, {})
        client.indices.delete.assert_not_called()
        client.indices.get.return_value = {ix.INDEX: {}}
        ix._recreate(client, ix.INDEX, {})
        client.indices.delete.assert_called_once_with(index="reuters21578")

    @patch.object(ix, "embed_articles")
    @patch.object(ix, "extract_georeferences")
    def test_alignment(self, geo, embed):
        batch = [{"title": "", "content": "", "dateline": ""}]
        for refs, vectors in [([], [None]), ([[]], []), ([[], []], [None]), ([[]], [None, None])]:
            geo.return_value = refs
            embed.return_value = vectors, 0
            with self.assertRaisesRegex(ValueError, "length mismatch"):
                ix._documents(batch, Counter())

    @patch.object(ix, "select_geopoint", return_value=(None, None))
    @patch.object(ix, "embed_articles")
    @patch.object(ix, "extract_georeferences")
    def test_document_order_empty_text_and_truncation(self, geo, embed, select):
        batch = [{"id": str(i), "title": title, "content": "", "dateline": "",
                  "places": ["usa"], "date": "1987-02-26T15:01:01"}
                 for i, title in enumerate(["", "February 22"])]
        geo.return_value = [[], [{"text": "Test"}]]
        embed.return_value = [None, [1.0] * 384], 1
        counts = Counter()
        for _ in range(2):
            empty, full = ix._documents(batch, counts)
        self.assertNotIn("places", geo.call_args.args[0][0])
        self.assertNotIn("content_vector", empty)
        self.assertIsNone(empty["geopoint"])
        self.assertEqual(empty["georeferences"], [])
        self.assertEqual(full["id"], "1")
        self.assertEqual(full["georeferences"], [{"text": "Test"}])
        self.assertEqual(full["temporal_expressions"][0]["value"], "1987-02-22")
        self.assertEqual(len(full["content_vector"]), 384)
        self.assertEqual(counts["truncated"], 2)

    @patch.object(ix, "_documents", return_value=[{"id": "7"}])
    @patch.object(ix.helpers, "streaming_bulk")
    def test_failure_log_and_counts(self, bulk, documents):
        client = Mock()
        client.count.return_value = {"count": 0}
        bulk.return_value = [(False, {"index": {"_id": "7", "status": 400, "error": {"reason": "bad date"}}})]
        log = StringIO()
        with redirect_stdout(StringIO()):
            counts = ix._populate(client, "fake", [{"id": "7"}], 1, log)
        self.assertEqual(json.loads(log.getvalue()), {"id": "7", "status": 400, "reason": "bad date"})
        with self.assertRaises(RuntimeError):
            ix._verify(counts, 1)
        with self.assertRaises(RuntimeError):
            ix._verify(dict(counts, indexed=1, failed=0), 1)
        with self.assertRaises(ValueError):
            ix._populate(client, "fake", [{"id": "7"}] * 2, 2, log)


class LocalIntegrationTests(unittest.TestCase):
    """Rebuild disposable real data twice and verify an unrelated control index survives."""
    def test_two_rebuilds_and_unrelated_index(self):
        client = ix._client()
        self.addCleanup(client.close)
        ix._check_server(client)
        target = "scrumir-14-test-" + uuid4().hex
        other = "scrumir-14-control-" + uuid4().hex
        client.indices.create(index=other, settings={"number_of_replicas": 0})
        self.addCleanup(client.indices.delete, index=other)
        client.index(index=other, id="keep", document={"value": "unchanged"})
        definition = json.loads(ix.MAPPING.read_text(encoding="utf-8"))
        client.indices.create(index=target, **definition)
        self.addCleanup(client.indices.delete, index=target, ignore_unavailable=True)
        for run in range(2):
            if run:
                # Only the UUID index just created by this test can be replaced here.
                with patch.object(ix, "INDEX", target):
                    ix._recreate(client, target, definition)
            source = list(islice(ix.parse_reuters(ix.RAW_DIR), 3))
            counts = ix._populate(client, target, source, 3, StringIO())
            ix._verify(counts, 3)
            doc = client.get(index=target, id="1")["_source"]
            self.assertEqual({k: doc[k] for k in source[0]}, source[0])
            self.assertEqual(doc["geopoint_source"], "dateline")
            self.assertTrue(doc["georeferences"])
            self.assertTrue(doc["temporal_expressions"])
            self.assertEqual(len(doc["content_vector"]), 384)
            control = client.get(index=other, id="keep")
            self.assertEqual(control["_source"], {"value": "unchanged"})
            self.assertEqual(control["_version"], 1)

        # Exercise an actual strict mapping rejection on the disposable index.
        bad = dict(source[0], id="99999", unexpected=True)
        log = StringIO()
        with redirect_stdout(StringIO()):
            counts = ix._populate(client, target, [bad], 1, log)
        self.assertEqual(counts["failed"], 1)
        failure = json.loads(log.getvalue())
        self.assertEqual((failure["id"], failure["status"]), ("99999", 400))
        self.assertIn("unexpected", failure["reason"])
        self.assertEqual(counts["es_count"], 3)
