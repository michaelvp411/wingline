# Dependency licenses

Wingline is AGPL-3.0-or-later. Every dependency below is under a permissive or weak-copyleft
license that can be combined with it. Licenses are read from each package's installed
metadata (`License-Expression`, `License`, classifiers, or the bundled LICENSE file), not
from memory. Update this list when `uv.lock` changes.

## Backend runtime (services/backend, `uv tree --no-dev`)

| Package | Version | License |
|---|---|---|
| annotated-doc | 0.0.5 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.15.1 | MIT |
| certifi | 2026.7.22 | MPL-2.0 |
| charset-normalizer | 3.5.2 | MIT |
| click | 8.5.0 | BSD-3-Clause |
| fastapi | 0.143.0 | MIT |
| fastembed | 0.9.0 | Apache-2.0 |
| filelock | 4.1.0 | MIT |
| flatbuffers | 25.12.19 | Apache-2.0 |
| fsspec | 2026.9.0 | BSD-3-Clause |
| h11 | 0.16.0 | MIT |
| hf-xet | 1.7.0 | Apache-2.0 |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpx | 0.28.1 | BSD-3-Clause |
| huggingface-hub | 1.33.0 | Apache-2.0 |
| idna | 3.20 | BSD-3-Clause |
| loguru | 0.7.3 | MIT |
| mmh3 | 5.3.1 | MIT |
| numpy | 2.5.3 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| onnxruntime | 1.31.0 | MIT |
| opentelemetry-api | 1.45.1 | Apache-2.0 (API only, via fastapi; no SDK or exporter is installed, so nothing is sent) |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pillow | 12.3.0 | MIT-CMU |
| protobuf | 7.36.2 | BSD-3-Clause |
| py-rust-stemmers | 0.1.8 | MIT (bundled LICENSE) |
| pydantic | 2.14.0 | MIT |
| pydantic-core | 2.50.0 | MIT |
| pyyaml | 6.0.3 | MIT |
| requests | 2.34.2 | Apache-2.0 |
| sqlite-vec | 0.1.9 | MIT OR Apache-2.0 |
| starlette | 1.7.0 | BSD-3-Clause |
| tokenizers | 0.23.3 | Apache-2.0 |
| tqdm | 4.70.1 | MPL-2.0 AND MIT |
| tree-sitter | 0.25.2 | MIT |
| tree-sitter-go | 0.25.0 | MIT |
| tree-sitter-typescript | 0.23.2 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.4 | MIT |
| urllib3 | 2.8.0 | MIT |
| uvicorn | 0.54.0 | BSD-3-Clause |

## Models (downloaded at first use, never committed)

| Model | Used for | License |
|---|---|---|
| snowflake/snowflake-arctic-embed-xs (Hugging Face `Snowflake/snowflake-arctic-embed-xs`, `onnx/model.onnx`) | local embeddings (D17) | Apache-2.0 (stated in the model card's License section; the card's metadata has no license field) |
