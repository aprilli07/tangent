"""The embedding model concepts were embedded with (pipelines/offline/embed_concepts.py)."""

from collections.abc import Callable, Sequence

import numpy as np

from ..settings import settings

Encoder = Callable[[Sequence[str]], np.ndarray]


def load_encoder(batch: int = 64) -> Encoder:
    import torch
    from sentence_transformers import SentenceTransformer

    device = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    model = SentenceTransformer(settings.embedding_model, device=device)
    model.max_seq_length = 256
    if device != "cpu":
        model.half()

    def encode(texts: Sequence[str]) -> np.ndarray:
        return model.encode(list(texts), batch_size=batch, normalize_embeddings=True,
                            convert_to_numpy=True).astype(np.float32)

    return encode
