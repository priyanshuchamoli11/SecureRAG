import threading
from typing import TYPE_CHECKING

from app.core.config import get_settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

_model_lock = threading.Lock()
_cached_model: "SentenceTransformer | None" = None
_cached_model_name: str | None = None


def _get_model() -> "SentenceTransformer":
    """Lazily load and cache the configured Sentence Transformers model."""
    global _cached_model, _cached_model_name

    model_name = get_settings().embedding_model_name
    if _cached_model is not None and _cached_model_name == model_name:
        return _cached_model

    with _model_lock:
        if _cached_model is not None and _cached_model_name == model_name:
            return _cached_model

        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(model_name)
        _cached_model = model
        _cached_model_name = model_name
        return model


def _validate_vectors(vectors: list[list[float]], expected_dim: int) -> None:
    for vec in vectors:
        if len(vec) != expected_dim:
            raise ValueError(
                f"Embedding dimension mismatch: expected {expected_dim}, got {len(vec)}."
            )


def generate_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate unit-normalized dense vector embeddings for a batch of texts."""
    if not texts:
        return []

    settings = get_settings()
    model = _get_model()
    raw = model.encode(
        texts,
        batch_size=settings.embedding_batch_size,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    vectors = [[float(x) for x in row] for row in raw.tolist()]
    _validate_vectors(vectors, settings.embedding_dimension)
    return vectors


def generate_query_embedding(query: str) -> list[float]:
    """Generate a unit-normalized embedding vector for a search query."""
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("Search query must not be empty.")
    return generate_embeddings([cleaned])[0]
