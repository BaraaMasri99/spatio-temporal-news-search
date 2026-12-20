"""Document and query embeddings for Reuters search.

Both paths use the same pinned MiniLM model and text normalization. Model loading
is lazy: importing this module does not download weights or start inference.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from threading import Lock
import unicodedata
from typing import Mapping, Sequence


# The chosen pretrained MiniLM model defines the 384-dimensional space shared by documents and queries.
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
VECTOR_DIMENSION = 384
MAX_WORD_PIECES = 256
DEFAULT_BATCH_SIZE = 32
MODEL_CACHE = Path(__file__).resolve().parents[2] / "data" / "cache" / "models"
_MODEL_LOAD_LOCK = Lock()


def normalize_text(text: str) -> str:
    """Normalize Unicode and spacing without changing words or case."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def document_text(article: Mapping[str, object]) -> str:
    """Place title first so the model keeps it when long articles truncate."""
    title = normalize_text(article.get("title", "") or "")
    content = normalize_text(article.get("content", "") or "")
    return "\n".join(part for part in (title, content) if part)


@lru_cache(maxsize=1)
def _load_model():   #MiniLM
    """
    Load and cache the pinned SentenceTransformer on first use. Check the agreed
    384-dimensional output and 256 word-piece limit before returning the model.
    """
    from sentence_transformers import SentenceTransformer

    MODEL_CACHE.mkdir(parents=True, exist_ok=True)
    model = SentenceTransformer(
        MODEL_NAME,
        revision=MODEL_REVISION,
        cache_folder=str(MODEL_CACHE),
    )
    if model.get_sentence_embedding_dimension() != VECTOR_DIMENSION:
        raise ValueError(f"Expected {VECTOR_DIMENSION}-dimensional embeddings")
    if model.max_seq_length != MAX_WORD_PIECES:
        raise ValueError(f"Expected a {MAX_WORD_PIECES}-word-piece input limit")
    return model


def count_truncated_texts(texts: Sequence[str], batch_size: int = DEFAULT_BATCH_SIZE) -> int:
    """Count inputs exceeding the model limit, including special tokens."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cleaned = [normalize_text(text) for text in texts]
    if not cleaned:
        return 0
    # A cached function can still run twice on simultaneous first calls.
    with _MODEL_LOAD_LOCK:
        model = _load_model()
    total = 0
    for start in range(0, len(cleaned), batch_size):
        # Count untruncated word pieces, including special tokens, before encoding clips the input.
        lengths = model.tokenizer(
            cleaned[start : start + batch_size],
            add_special_tokens=True,
            truncation=False,
            padding=False,
            return_length=True,
            verbose=False,
        )["length"]
        total += sum(length > MAX_WORD_PIECES for length in lengths)
    return total


def embed_texts(texts: list[str], batch_size: int = DEFAULT_BATCH_SIZE) -> list[list[float]]:
    """Encode nonempty texts using the model's batch-size setting.

    Empty strings are handled by ``embed_articles`` or ``embed_query``; this
    lower-level interface requires every input to have actual text.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cleaned = [normalize_text(text) for text in texts]
    if any(not text for text in cleaned):
        raise ValueError("embed_texts requires nonempty text")
    if not cleaned:
        return []
    with _MODEL_LOAD_LOCK:
        model = _load_model()
    vectors = model.encode(
        cleaned,
        batch_size=batch_size,
        convert_to_numpy=True,
        show_progress_bar=False,
        normalize_embeddings=False,
    )
    result = [vector.tolist() for vector in vectors]
    if any(len(vector) != VECTOR_DIMENSION for vector in result):
        raise ValueError(f"Expected {VECTOR_DIMENSION}-dimensional embeddings")
    return result


def embed_articles(
    articles: Sequence[Mapping[str, object]], batch_size: int = DEFAULT_BATCH_SIZE
) -> tuple[list[list[float] | None], int]:
    """Return vectors aligned with articles, plus the number truncated.

    Empty title+content yields ``None`` and must be omitted from Elasticsearch's
    dense_vector field. Call this on indexer batches and sum truncation counts.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    texts = [document_text(article) for article in articles]
    nonempty = [text for text in texts if text]
    if not nonempty:
        return [None] * len(texts), 0
    truncated = count_truncated_texts(nonempty, batch_size=batch_size)
    vectors = iter(embed_texts(nonempty, batch_size=batch_size))
    # Reinsert empty-document slots without shifting embeddings to different Reuters IDs.
    return [next(vectors) if text else None for text in texts], truncated


def embed_query(text: str) -> list[float] | None:
    """Encode a query's text component; no semantic signal for blank text."""
    cleaned = normalize_text(text)
    return embed_texts([cleaned])[0] if cleaned else None
