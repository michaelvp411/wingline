# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local embeddings: an ONNX model run on the CPU by fastembed (decision D5, D17).

Nothing leaves the machine. The model (~67 MB) downloads from Hugging Face on first
use into fastembed's cache, then works offline.
"""

MODEL = "BAAI/bge-small-en-v1.5"  # picked by measurement, see D17


class LocalEmbedding:
    name = f"fastembed:{MODEL}"
    dim = 384

    def __init__(self) -> None:
        from fastembed import TextEmbedding  # imported here: slow to import, unused by tests

        self._model = TextEmbedding(MODEL)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts, batch_size=32)]

    def embed_query(self, text: str) -> list[float]:
        # bge wants an instruction prefix on queries; query_embed adds it.
        return next(iter(self._model.query_embed(text))).tolist()
