"""Proveedor de embeddings local (fastembed/ONNX). Sin red mas alla de la descarga del modelo."""
import os

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL = os.environ.get("HX_EMBED_MODEL", DEFAULT_MODEL)

_model = None
_state = None


def available():
    global _state
    if _state is None:
        try:
            from fastembed import TextEmbedding  # noqa: F401
            import numpy  # noqa: F401
            _state = True
        except Exception:
            _state = False
    return _state


def _get():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(model_name=MODEL)
    return _model


def embed_many(texts):
    """Devuelve matriz float32 normalizada (n, dim)."""
    import numpy as np
    vecs = list(_get().embed(list(texts)))
    a = np.asarray(vecs, dtype="float32")
    n = np.linalg.norm(a, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return a / n


def embed_one(text):
    return embed_many([text])[0]
