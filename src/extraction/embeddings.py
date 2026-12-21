"""Create document and query vectors using the same MiniLM model. Load the model when needed."""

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
    """Clean Unicode and spaces while keeping the words and case."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    # Convert equivalent Unicode characters to a standard form.
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Create a list of cleaned lines with single spaces between words.
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def document_text(article: Mapping[str, object]) -> str:
    """Put the title first so it stays when long articles are cut short."""
    title = normalize_text(article.get("title", "") or "")
    content = normalize_text(article.get("content", "") or "")
    # Join the nonempty title and body with a newline.
    return "\n".join(part for part in (title, content) if part)


# Keep one loaded model in memory so later calls reuse it.
@lru_cache(maxsize=1)
def _load_model():   #MiniLM
    """Load MiniLM once and check for 384 numbers per vector and a 256 word-piece limit."""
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
    """Count texts longer than the model's limit, including special tokens."""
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
        # Count all word pieces before the model cuts long text to 256.
        lengths = model.tokenizer(
            cleaned[start : start + batch_size],
            add_special_tokens=True,
            truncation=False,
            padding=False,
            return_length=True,
            verbose=False,
        )["length"]
        # Count each input that is longer than 256 word pieces.
        total += sum(length > MAX_WORD_PIECES for length in lengths)
    return total


def embed_texts(texts: list[str], batch_size: int = DEFAULT_BATCH_SIZE) -> list[list[float]]:
    """Create vectors in batches for texts that are not empty."""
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
    # Convert NumPy vectors to Python lists for JSON and Elasticsearch.
    result = [vector.tolist() for vector in vectors]
    if any(len(vector) != VECTOR_DIMENSION for vector in result):
        raise ValueError(f"Expected {VECTOR_DIMENSION}-dimensional embeddings")
    return result


def embed_articles(
    articles: Sequence[Mapping[str, object]], batch_size: int = DEFAULT_BATCH_SIZE
) -> tuple[list[list[float] | None], int]:
    """Return one vector per article and the number of texts cut short. Use None for empty articles."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    texts = [document_text(article) for article in articles]
    # Only send articles containing text to the model.
    nonempty = [text for text in texts if text]
    if not nonempty:
        return [None] * len(texts), 0
    truncated = count_truncated_texts(nonempty, batch_size=batch_size)
    vectors = iter(embed_texts(nonempty, batch_size=batch_size))
    # Put None back in the empty article positions so vectors stay with their own articles.
    return [next(vectors) if text else None for text in texts], truncated


def embed_query(text: str) -> list[float] | None:
    """Create a vector from the query text. Return None when it is empty."""
    cleaned = normalize_text(text)
    # Use the same encoder as documents and return the single query vector.
    return embed_texts([cleaned])[0] if cleaned else None
