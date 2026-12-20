"""Focused contract tests; no model download is needed to run these."""

from array import array
from concurrent.futures import ThreadPoolExecutor
import json
from math import isfinite, sqrt
import os
from pathlib import Path
import sys
from threading import Barrier
from time import sleep
import types
import unittest
from unittest.mock import patch

from src.extraction import embeddings


class FakeTokenizer:
    """Provide controlled token lengths for truncation tests."""
    def __call__(self, texts, **kwargs):
        assert kwargs["truncation"] is False
        assert kwargs["add_special_tokens"] is True
        return {"length": [len(text.split()) + 2 for text in texts]}


class FakeModel:
    """Record embedding calls and return controlled vectors to check batching."""
    max_seq_length = embeddings.MAX_WORD_PIECES

    def __init__(self):
        self.tokenizer = FakeTokenizer()
        self.calls = []

    def get_sentence_embedding_dimension(self):
        return embeddings.VECTOR_DIMENSION

    def encode(self, texts, **kwargs):
        self.calls.append((texts, kwargs))
        return [array("f", [float(len(text))] * embeddings.VECTOR_DIMENSION) for text in texts]


class EmbeddingTests(unittest.TestCase):
    """Check normalization, dimensions, truncation and empty text with a fake model."""
    def setUp(self):
        self.model = FakeModel()
        self.model_patch = patch.object(embeddings, "_load_model", return_value=self.model)
        self.model_patch_obj = self.model_patch.start()
        self.addCleanup(self.model_patch.stop)

    def test_preprocessing_preserves_case_and_document_order(self):
        article = {"title": "  BAHIA\tCOCOA ", "content": "Showers  continued\r\n in Bahia"}
        self.assertEqual(embeddings.document_text(article), "BAHIA COCOA\nShowers continued\nin Bahia")
        self.assertEqual(embeddings.normalize_text("Ｃｏｃｏａ"), "Cocoa")
        self.assertEqual(embeddings.normalize_text("OPEC\u0085oil\u2009prices"), "OPEC oil prices")

    def test_batch_vectors_are_384_dimensional(self):
        vectors = embeddings.embed_texts(["Cocoa harvest", "OPEC oil"], batch_size=2)
        self.assertEqual(len(vectors), 2)
        self.assertTrue(all(len(vector) == 384 for vector in vectors))
        self.assertEqual(self.model.calls[0][0], ["Cocoa harvest", "OPEC oil"])
        self.assertEqual(self.model.calls[0][1]["batch_size"], 2)

    def test_empty_text_is_skipped_without_loading_model(self):
        self.assertEqual(embeddings.embed_texts([]), [])
        self.assertIsNone(embeddings.embed_query(" \t "))
        self.assertEqual(embeddings.embed_articles([{"title": "", "content": ""}]), ([None], 0))
        self.model_patch_obj.assert_not_called()

    def test_blank_batch_member_is_rejected_and_bad_batch_size_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonempty"):
            embeddings.embed_texts(["cocoa", "  "])
        with self.assertRaisesRegex(ValueError, "batch_size"):
            embeddings.embed_texts(["cocoa"], batch_size=0)

    def test_article_vectors_align_with_missing_text_and_count_truncation(self):
        long_body = "word " * 255
        articles = [
            {"title": "TITLE", "content": long_body},
            {"title": "", "content": ""},
            {"title": "COCOA", "content": ""},
        ]
        vectors, truncated = embeddings.embed_articles(articles, batch_size=2)
        self.assertEqual(len(vectors), 3)
        self.assertEqual(truncated, 1)
        self.assertEqual(len(vectors[0]), 384)
        self.assertIsNone(vectors[1])
        self.assertEqual(len(vectors[2]), 384)
        self.assertTrue(self.model.calls[0][0][0].startswith("TITLE\n"))

    def test_query_uses_same_preprocessing_and_model(self):
        vector = embeddings.embed_query("  ＯＰＥＣ   oil ")
        self.assertEqual(len(vector), 384)
        self.assertEqual(self.model.calls[0][0], ["OPEC oil"])


class ModelLoadingTests(unittest.TestCase):
    """Verify the pinned model configuration and lazy-loader validation."""
    def test_pinned_model_revision_and_dimension_are_checked(self):
        seen = {}

        def construct(name, **kwargs):
            seen["name"] = name
            seen.update(kwargs)
            return FakeModel()

        fake_package = types.SimpleNamespace(SentenceTransformer=construct)
        embeddings._load_model.cache_clear()
        with patch.dict(sys.modules, {"sentence_transformers": fake_package}):
            model = embeddings._load_model()
        self.assertEqual(model.get_sentence_embedding_dimension(), 384)
        self.assertEqual(seen["name"], embeddings.MODEL_NAME)
        self.assertEqual(seen["revision"], embeddings.MODEL_REVISION)
        self.assertEqual(seen["cache_folder"], str(embeddings.MODEL_CACHE))
        embeddings._load_model.cache_clear()

    def test_concurrent_first_queries_load_model_once(self):
        model = FakeModel()
        calls = []
        ready = Barrier(2)

        def construct(*args, **kwargs):
            calls.append(1)
            sleep(0.05)  # Allow both first queries to reach model initialization.
            return model

        def query(text):
            ready.wait()
            return embeddings.embed_query(text)

        embeddings._load_model.cache_clear()
        self.addCleanup(embeddings._load_model.cache_clear)
        with patch.dict(sys.modules, {"sentence_transformers": types.SimpleNamespace(SentenceTransformer=construct)}):
            with ThreadPoolExecutor(max_workers=2) as executor:
                vectors = list(executor.map(query, ["cocoa", "oil"]))
        self.assertEqual(len(calls), 1)
        self.assertEqual([len(vector) for vector in vectors], [384, 384])


@unittest.skipUnless(os.getenv("IR_TEST_REAL_EMBEDDINGS") == "1", "real MiniLM test is opt-in")
class RealEmbeddingTests(unittest.TestCase):
    """Exercise actual MiniLM inference and semantic similarity when enabled."""
    def test_document_query_and_truncation_with_pinned_model(self):
        fixture = Path(__file__).parent / "fixtures" / "article_parsed.json"
        cocoa = json.loads(fixture.read_text(encoding="utf-8"))
        oil = {"title": "OPEC CUTS OIL OUTPUT"}
        # 254 single-piece words plus two special tokens fill the model window.
        prefix = " ".join(["word"] * 254)
        articles = [cocoa, {}, oil, {"title": prefix}, {"title": prefix, "content": "oil prices"}]
        vectors, truncated = embeddings.embed_articles(articles, batch_size=2)

        self.assertEqual(len(vectors), len(articles))
        self.assertIsNone(vectors[1])
        self.assertIsNone(embeddings.embed_query(" \t "))
        self.assertEqual(truncated, 1)
        for vector in (vectors[0], vectors[2], vectors[3], vectors[4]):
            self.assertEqual(len(vector), 384)
            self.assertTrue(all(isfinite(value) for value in vector))

        def cosine(left, right):
            return sum(a * b for a, b in zip(left, right)) / sqrt(
                sum(a * a for a in left) * sum(b * b for b in right)
            )

        same_text = embeddings.embed_query(embeddings.document_text(cocoa))
        query = embeddings.embed_query("cocoa harvest")
        related = cosine(query, vectors[0])
        unrelated = cosine(query, vectors[2])
        print(f"\nMiniLM cosine: cocoa={related:.4f}, oil={unrelated:.4f}")
        self.assertAlmostEqual(cosine(same_text, vectors[0]), 1.0, places=6)
        self.assertGreater(related, unrelated)
        self.assertAlmostEqual(cosine(vectors[3], vectors[4]), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
