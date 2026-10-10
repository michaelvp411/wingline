# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local embeddings: an ONNX model run on the CPU by fastembed (decisions D5, D17).

Nothing leaves the machine. The model (~90 MB) downloads from Hugging Face on first
use into fastembed's cache, then works offline.
"""

import os

MODEL = "snowflake/snowflake-arctic-embed-xs"  # picked by measurement, see D17
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # from model card


class LocalEmbedding:
    name = f"fastembed:{MODEL}"
    dim = 384

    def __init__(self) -> None:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")  # no telemetry (CLAUDE.md)
        from fastembed import TextEmbedding  # imported here: slow to import, unused by tests

        self._model = TextEmbedding(MODEL)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts, batch_size=32)]

    def embed_query(self, text: str) -> list[float]:
        return self.embed([QUERY_PREFIX + text])[0]
