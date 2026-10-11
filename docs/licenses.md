# Dependency licenses

Wingline is AGPL-3.0-or-later. This file lists every third-party dependency in the lockfiles and whether its license is compatible.
Every license below was read from package metadata (Python distribution metadata, `package-lock.json`, `cargo metadata`), not written from memory.
Snapshot: 2026-10-11. Python updated for ingestion (#9), retrieval (#10), the LLM adapters (#13), the WebSocket API (#16, websockets) and live transcription (#21, numpy now direct; no new packages); npm from the desktop skeleton (#5); Rust updated for audio capture (#22: cpal, wasapi, tungstenite, serde).

## Summary

| Ecosystem | Packages | Shipped / runtime | Dev or build-only | Needs review |
|---|---|---|---|---|
| Python (`services/backend/uv.lock`) | 57 | 52 | 7 (colorama and packaging are also runtime) | 0 |
| npm (`package-lock.json`) | 59 | 3 | 56 | 0 |
| Rust (`apps/desktop/src-tauri/Cargo.lock`, macOS + Windows targets) | 288 | 229 | 59 | 0 |

**Verdict: no incompatible licenses found.** Everything is permissive (MIT, BSD, ISC, Apache-2.0, Zlib, Unicode-3.0, 0BSD, CC0, Unlicense, PSF-2.0), MPL-2.0, or a dual/multi-license with at least one of those options.

Notes (compatible, no action needed):
- **`A OR B` expressions:** Wingline relies on the MIT option wherever MIT is offered (Apache-2.0 also works with AGPL-3.0, so either option is fine). For `Apache-2.0 OR BSD-2-Clause` (packaging) we rely on BSD-2-Clause.
- **MPL-2.0** (file-level copyleft, explicitly compatible with GPL/AGPL via MPL §3.3). npm: lightningcss is a Vite build tool, not shipped. Rust: cssparser, selectors, dtoa-short and option-ext are compiled into the desktop app (pulled in by Tauri). We don't modify them. If we ever do, the modified files stay MPL-2.0 and their source must be published.
- **`AND` expressions** (`(MIT OR Apache-2.0) AND Unicode-3.0`, `Apache-2.0 AND MIT`, `BSD-3-Clause AND MIT`): all parts are permissive, so we meet both.
- **MPL-2.0 Python runtime packages**: certifi (CA bundle) and tqdm (`MPL-2.0 AND MIT`), pulled in by fastembed/huggingface-hub. Unmodified, so nothing to do.
- **PSF-2.0** (typing-extensions): permissive. The FSF lists the Python license as GPL-compatible.
- **colorama** (Windows-only dev dependency of pytest): its metadata gives only the classifier `OSI Approved :: BSD License` with no variant. Every BSD variant is compatible, and it's dev-only.
- **Non-crate runtime pieces:** the desktop app uses the OS webview (WKWebView on macOS, WebView2 on Windows). These are system components, not bundled dependencies.

## Needs review

None. Nothing is GPL-2.0-only, SSPL, BUSL, Commons Clause, proprietary, `UNKNOWN`, or missing a license.

## Models (downloaded at first use, never committed)

| Model | Used for | License |
|---|---|---|
| snowflake/snowflake-arctic-embed-xs (Hugging Face `Snowflake/snowflake-arctic-embed-xs`, `onnx/model.onnx`) | local embeddings (D17) | Apache-2.0 (stated in the model card's License section; the card's metadata has no license field) |

## Hosted services (no code dependency)

Live transcription calls OpenAI's Realtime API over a plain WebSocket (the `websockets` package, no vendor SDK). `scripts/make_audio_fixtures.py` calls OpenAI's speech endpoint (`gpt-4o-mini-tts`) to make test audio, which stays in the gitignored `eval/audio/` and is never committed or shipped. Both are used under OpenAI's API terms, not a code license.

## Python

Runtime is the `uv tree --universal --no-dev` set. Licenses come from `License-Expression` unless marked: (L) = the `License` field, (C) = a trove classifier only, (P) = PyPI JSON metadata for a package that doesn't install on Linux.

| Package | Version | License | Direct / transitive | Runtime / dev |
|---|---|---|---|---|
| anthropic | 1.13.0 | MIT (L) | direct | runtime |
| fastapi | 0.143.0 | MIT | direct | runtime |
| fastembed | 0.9.0 | Apache-2.0 | direct | runtime |
| httpx2 | 2.13.1 | BSD-3-Clause | direct | runtime |
| pydantic | 2.14.0 | MIT | direct | runtime |
| sqlite-vec | 0.1.9 | MIT OR Apache-2.0 | direct | runtime |
| tree-sitter | 0.25.2 | MIT | direct | runtime |
| tree-sitter-go | 0.25.0 | MIT | direct | runtime |
| tree-sitter-typescript | 0.23.2 | MIT | direct | runtime |
| uvicorn | 0.54.0 | BSD-3-Clause | direct | runtime |
| websockets | 17.2 | BSD-3-Clause | direct | runtime |
| numpy | 2.5.3 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | direct | runtime |
| annotated-doc | 0.0.5 | MIT | transitive | runtime |
| annotated-types | 0.8.0 | MIT | transitive | runtime |
| anyio | 4.15.1 | MIT | transitive | runtime |
| certifi | 2026.7.22 | MPL-2.0 | transitive | runtime |
| docstring-parser | 0.18.0 | MIT (L) | transitive | runtime |
| charset-normalizer | 3.5.2 | MIT | transitive | runtime |
| click | 8.5.0 | BSD-3-Clause | transitive | runtime |
| colorama | 0.4.6 | BSD (C, P; Windows only, via click/loguru/tqdm) | transitive | runtime |
| filelock | 4.1.0 | MIT | transitive | runtime |
| flatbuffers | 25.12.19 | Apache-2.0 | transitive | runtime |
| fsspec | 2026.9.0 | BSD-3-Clause | transitive | runtime |
| h11 | 0.16.0 | MIT | transitive | runtime |
| httpcore2 | 2.13.1 | BSD-3-Clause | transitive | runtime |
| httpx2-jsfetch | 1.0 | BSD-3-Clause (P; emscripten only) | transitive | runtime |
| hf-xet | 1.7.0 | Apache-2.0 | transitive | runtime |
| httpcore | 1.0.9 | BSD-3-Clause | transitive | runtime |
| httpx | 0.28.1 | BSD-3-Clause | transitive | runtime |
| huggingface-hub | 1.33.0 | Apache-2.0 | transitive | runtime |
| idna | 3.20 | BSD-3-Clause | transitive | runtime |
| jiter | 0.17.0 | MIT | transitive | runtime |
| loguru | 0.7.3 | MIT | transitive | runtime |
| mmh3 | 5.3.1 | MIT | transitive | runtime |
| onnxruntime | 1.31.0 | MIT | transitive | runtime |
| opentelemetry-api | 1.45.1 | Apache-2.0 (API only, via fastapi; no SDK or exporter is installed, so nothing is sent) | transitive | runtime |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | transitive | runtime |
| pillow | 12.3.0 | MIT-CMU | transitive | runtime |
| protobuf | 7.36.2 | BSD-3-Clause | transitive | runtime |
| py-rust-stemmers | 0.1.8 | MIT (bundled LICENSE) | transitive | runtime |
| pydantic-core | 2.50.0 | MIT | transitive | runtime |
| pyyaml | 6.0.3 | MIT | transitive | runtime |
| requests | 2.34.2 | Apache-2.0 | transitive | runtime |
| sniffio | 1.3.1 | MIT OR Apache-2.0 (L) | transitive | runtime |
| starlette | 1.7.0 | BSD-3-Clause | transitive | runtime |
| tokenizers | 0.23.3 | Apache-2.0 | transitive | runtime |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | transitive | runtime |
| truststore | 0.10.4 | MIT | transitive | runtime |
| typing-extensions | 4.16.0 | PSF-2.0 | transitive | runtime |
| typing-inspection | 0.4.4 | MIT | transitive | runtime |
| urllib3 | 2.8.0 | MIT | transitive | runtime |
| win32-setctime | 1.2.0 | MIT (P; Windows only, via loguru) | transitive | runtime |
| pytest | 9.1.1 | MIT | direct | dev |
| ruff | 0.17.0 | MIT | direct | dev |
| colorama | 0.4.6 | BSD (C, P; Windows only) | transitive | dev |
| iniconfig | 2.3.1 | MIT | transitive | dev |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | transitive | dev |
| pluggy | 1.6.0 | MIT (L) | transitive | dev |
| pygments | 2.21.0 | BSD-2-Clause | transitive | dev |

Build backend: hatchling (MIT per PyPI, unpinned in `[build-system]`, so it isn't in `uv.lock`). It's used only to build the `wingline` wheel.

Direct runtime counts: MIT 6, BSD-3-Clause 2, Apache-2.0 1, MIT OR Apache-2.0 1. Dev counts: MIT 4, BSD-2-Clause 1, Apache-2.0 OR BSD-2-Clause 1, BSD 1.

## npm

Only `react`, `react-dom`, `scheduler` and `@tauri-apps/api` end up in the app bundle. Everything else is a dev or build tool (`"dev": true` in the lockfile). Platform-specific binaries (`@rolldown/binding-*`, `@tauri-apps/cli-*`, `lightningcss-*`, `fsevents`) are optional packages, and npm installs only the one that matches the host.

| Package | Version | License | Direct / transitive | Shipped / dev |
|---|---|---|---|---|
| react | 19.3.0 | MIT | direct | shipped |
| react-dom | 19.3.0 | MIT | direct | shipped |
| scheduler | 0.28.0 | MIT | transitive | shipped |
| @tauri-apps/api | 2.12.2 | Apache-2.0 OR MIT | direct | shipped (console UI #17: always-on-top window call) |
| @tauri-apps/cli | 2.12.1 | Apache-2.0 OR MIT | direct | dev |
| @types/react | 19.3.0 | MIT | direct | dev |
| @types/react-dom | 19.3.0 | MIT | direct | dev |
| vite | 8.3.4 | MIT | direct | dev |
| typescript | 5.9.3 | Apache-2.0 | direct (root) | dev |

Transitive dev/build packages, grouped by license:
- **MIT** (25): @oxc-project/types 0.153.0, @rolldown/binding-* 1.2.13 (15 platform packages), @rolldown/pluginutils 1.0.1, csstype 3.2.3, fdir 6.5.0, fsevents 2.3.3, nanoid 3.3.20, picomatch 4.0.7, postcss 8.5.29, rolldown 1.2.13, tinyglobby 0.2.17.
- **Apache-2.0 OR MIT** (11): @tauri-apps/cli-* 2.12.1 (11 platform packages).
- **MPL-2.0** (12): lightningcss 1.33.0 and lightningcss-* 1.33.0 (11 platform packages). Build-time CSS tool used by Vite, not shipped.
- **Apache-2.0** (1): detect-libc 2.1.2.
- **BSD-3-Clause** (1): source-map-js 1.2.2.
- **ISC** (1): picocolors 1.1.1.

npm counts: MIT 31 (3 shipped), Apache-2.0 OR MIT 13 (1 shipped), MPL-2.0 12, Apache-2.0 2, BSD-3-Clause 1, ISC 1.

## Rust

Source: `cargo metadata --locked --filter-platform <target>` for `aarch64-apple-darwin`, `x86_64-apple-darwin` and `x86_64-pc-windows-msvc`. The list is the union of the packages each target actually resolves (288 of the 435 crates in `Cargo.lock`). The other 147 are Linux, Android or iOS only (GTK/WebKitGTK stack and similar). We don't ship those, but they're all permissive too. One of them, `MIT OR Apache-2.0 OR LGPL-2.1-or-later`, offers MIT.

Direct dependencies:

| Crate | Version | License | Kind |
|---|---|---|---|
| tauri | 2.12.2 | Apache-2.0 OR MIT | runtime |
| tauri-build | 2.7.1 | Apache-2.0 OR MIT | build-only |
| cpal | 0.18.2 | Apache-2.0 | runtime, macOS only (mic + system-audio tap) |
| wasapi | 0.26.0 | MIT | runtime, Windows only (mic + loopback) |
| tungstenite | 0.30.0 | MIT OR Apache-2.0 | runtime (audio WebSocket to the backend) |
| serde | 1.0.229 | MIT OR Apache-2.0 | runtime (already transitive via Tauri; now direct) |

All 288 crates (the direct ones included), grouped by license expression exactly as the metadata spells it (`/` is the old spelling of `OR`).
`(b)` = build-only: reached only through build scripts or proc-macros, so it isn't linked into the app. Unmarked = linked into the app. `cargo metadata` unifies features across host and target, so the runtime set slightly over-counts.
`[mac]` / `[win]` = resolved for that OS only.

**`MIT OR Apache-2.0`** (143; 116 runtime, 27 build-only): anyhow 1.0.104, base64 0.21.7 [mac], base64 0.22.1 (b), base64 0.23.1, bitflags 2.13.2, block-buffer 0.10.4 (b), block-buffer 0.12.1, camino 1.2.6, cargo-platform 0.1.9, cc 1.6.0 (b), cfg-if 1.0.5, chacha20 0.10.2, chrono 0.4.45, cookie 0.18.2, core-foundation 0.10.1 [mac], core-foundation-sys 0.8.7 [mac], core-graphics 0.25.0 [mac], core-graphics-types 0.2.0 [mac], cpufeatures 0.2.17 (b), cpufeatures 0.3.1, crc32fast 1.5.2, crossbeam-channel 0.5.17, crossbeam-utils 0.8.23, crypto-common 0.1.7 (b), crypto-common 0.2.2, dasp_sample 0.11.0 [mac], defmt 1.1.1, defmt-macros 1.1.1 (b), defmt-parser 1.0.0 (b), deranged 0.5.8, digest 0.10.7 (b), digest 0.11.3, dirs 7.0.0, dirs-sys 0.5.0, displaydoc 0.2.7 (b), dtoa 1.0.11, dyn-clone 1.0.20, embed_plist 1.2.2 [mac], erased-serde 0.4.10, fdeflate 0.3.7, find-msvc-tools 0.1.14 (b), flate2 1.1.10, form_urlencoded 1.2.2, getrandom 0.3.4, getrandom 0.4.3, glob 0.3.4, hashbrown 0.12.3, hashbrown 0.17.1, heck 0.5.0, hex 0.4.3, html5ever 0.39.0, http 1.5.0, httparse 1.10.1, hybrid-array 0.4.15, iana-time-zone 0.1.65 [mac], idna 1.1.0, itoa 1.0.18, jsonptr 0.7.1, keyboard-types 0.8.3, libc 0.2.190, lock_api 0.4.14, log 0.4.34, markup5ever 0.39.0, mime 0.3.17, num-conv 0.2.2, num-integer 0.1.47 [win], num-traits 0.2.19, once_cell 1.21.4, parking_lot 0.12.5, parking_lot_core 0.9.12, percent-encoding 2.3.2, png 0.17.16 (b), png 0.18.1, powerfmt 0.2.1, proc-macro2 1.0.107, quote 1.0.47, rand 0.10.3, rand_core 0.10.1, ref-cast 1.0.27, ref-cast-impl 1.0.27 (b), regex 1.13.1, regex-automata 0.4.18, regex-syntax 0.8.11, rustc_version 0.4.1 (b), scopeguard 1.2.0, semver 1.0.28, serde 1.0.229, serde-untagged 0.1.9, serde_core 1.0.229, serde_derive 1.0.229 (b), serde_derive_internals 0.29.1 (b), serde_json 1.0.151, serde_repr 0.1.21 (b), serde_spanned 1.1.2, serde_with 3.24.0, serde_with_macros 3.24.0 (b), serialize-to-javascript 0.1.2, serialize-to-javascript-impl 0.1.2 (b), servo_arc 0.4.3, sha1 0.11.0, sha2 0.10.9 (b), shlex 2.0.1 (b), siphasher 1.0.4, smallvec 1.16.2, socket2 0.6.5, softbuffer 0.4.8 [win], stable_deref_trait 1.2.1, string_cache 0.9.0, string_cache_codegen 0.6.1 (b), swift-rs 1.0.8 [mac], syn 2.0.119 (b), syn 3.0.6 (b), tendril 0.5.1, thiserror 2.0.21, thiserror-impl 2.0.21 (b), time 0.3.55, time-core 0.1.9, time-macros 0.2.32 (b), toml 1.1.8+spec-1.1.0, toml_datetime 1.1.2+spec-1.1.0, toml_parser 1.1.5+spec-1.1.0, toml_writer 1.1.3+spec-1.1.0, tray-icon 0.25.1, tungstenite 0.30.0, typeid 1.0.3, typenum 1.20.1, unicode-segmentation 1.13.3 [win], url 2.5.8, web-time 1.1.0, web_atoms 0.2.6, windows 0.62.2 [win], windows-collections 0.3.2 [win], windows-core 0.62.2 [win], windows-future 0.3.2 [win], windows-implement 0.60.2 (b) [win], windows-interface 0.59.3 (b) [win], windows-link 0.2.1 [win], windows-numerics 0.3.1 [win], windows-result 0.4.1 [win], windows-strings 0.5.1 [win], windows-sys 0.61.2 [win], windows-threading 0.2.1 [win], windows-version 0.1.7 [win]

**`MIT`** (49; 31 runtime, 18 build-only): block2 0.6.2 [mac], bytes 1.12.1, cargo_metadata 0.19.2, cfb 0.14.0, darling 0.24.1 (b), darling_core 0.24.1 (b), darling_macro 0.24.1 (b), data-encoding 2.11.1, derive_more 2.1.1, derive_more-impl 2.1.1 (b), dom_query 0.28.0, embed-resource 3.0.12 (b), generic-array 0.14.7 (b), ico 0.5.0 (b), infer 0.22.0, mio 1.2.4, new_debug_unreachable 1.0.6, objc2 0.6.5 [mac], objc2-encode 4.1.0 [mac], objc2-foundation 0.3.2 [mac], phf 0.13.1, phf_codegen 0.13.1 (b), phf_generator 0.13.1 (b), phf_macros 0.13.1 (b), phf_shared 0.13.1, plist 1.10.1, precomputed-hash 0.1.1, quick-xml 0.42.0, schemars 0.8.22, schemars 0.9.0, schemars 1.2.2, schemars_derive 0.8.22 (b), simd-adler32 0.3.10, strsim 0.11.1 (b), synstructure 0.14.0 (b), tauri-winres 0.3.6 (b), tokio 1.53.2, tracing 0.1.44 [win], tracing-core 0.1.36 [win], urlpattern 0.6.0, vswhom 0.1.0 (b) [win], vswhom-sys 0.1.3 (b) [win], wasapi 0.26.0 [win], webview2-com 0.39.1 [win], webview2-com-macros 0.8.1 (b) [win], webview2-com-sys 0.39.1 [win], winnow 1.0.4, winreg 0.56.0 (b) [win], zmij 1.0.23

**`Apache-2.0 OR MIT`** (25; 19 runtime, 6 build-only): autocfg 1.5.1 (b), bit-set 0.8.0, bit-vec 0.8.0, cargo_toml 1.0.1 (b), const-oid 0.10.2, ctor 1.0.13, equivalent 1.0.2, fastrand 2.5.0 (b), idna_adapter 1.2.2, indexmap 1.9.3, indexmap 2.14.2, muda 0.20.0, pin-project-lite 0.2.17, rustc-hash 2.1.3, tauri 2.12.2, tauri-build 2.7.1 (b), tauri-codegen 2.7.1 (b), tauri-macros 2.7.1 (b), tauri-runtime 2.12.1, tauri-runtime-wry 2.12.1, tauri-utils 2.10.1, utf8_iter 1.0.4, uuid 1.28.0, window-vibrancy 0.8.1, wry 0.57.0

**`Unicode-3.0`** (18; 15 runtime, 3 build-only): icu_collections 2.3.0, icu_locale_core 2.3.0, icu_normalizer 2.3.0, icu_normalizer_data 2.3.0, icu_properties 2.3.0, icu_properties_data 2.3.0, icu_provider 2.3.1, litemap 0.8.3, potential_utf 0.1.6, tinystr 0.8.4, writeable 0.6.4, yoke 0.8.3, yoke-derive 0.8.4 (b), zerofrom 0.1.8, zerofrom-derive 0.1.8 (b), zerotrie 0.2.5, zerovec 0.11.8, zerovec-derive 0.11.6 (b)

**`Zlib OR Apache-2.0 OR MIT`** (12; 12 runtime, 0 build-only): dispatch2 0.3.1 [mac], objc2-app-kit 0.3.2 [mac], objc2-audio-toolbox 0.3.2 [mac], objc2-core-audio 0.3.2 [mac], objc2-core-audio-types 0.3.2 [mac], objc2-core-foundation 0.3.2 [mac], objc2-core-graphics 0.3.2 [mac], objc2-exception-helper 0.1.1 [mac], objc2-io-surface 0.3.2 [mac], objc2-quartz-core 0.3.2 [mac], objc2-web-kit 0.3.2 [mac], tinyvec 1.13.3

**`MIT/Apache-2.0`** (9; 6 runtime, 3 build-only): bitflags 1.3.2, bs58 0.5.1, coreaudio-rs 0.14.2 [mac], foreign-types 0.5.0 [mac], foreign-types-macros 0.2.4 (b) [mac], foreign-types-shared 0.3.1 [mac], ident_case 1.0.1 (b), json-patch 4.2.0, version_check 0.9.5 (b)

**`Unlicense OR MIT`** (8; 7 runtime, 1 build-only): aho-corasick 1.1.5, byteorder 1.5.0 (b), jiff 0.2.38, jiff-core 0.1.1, jiff-tzdb 0.1.9 [win], jiff-tzdb-platform 0.1.3 [win], memchr 2.8.3, winapi-util 0.1.11 [win]

**`MPL-2.0`** (5; 4 runtime, 1 build-only): cssparser 0.37.0, cssparser-macros 0.7.1 (b), dtoa-short 0.3.5, option-ext 0.2.0, selectors 0.38.0

**`Apache-2.0`** (2; 2 runtime, 0 build-only): cpal 0.18.2 [mac], tao 0.37.1

**`BSD-3-Clause`** (2; 2 runtime, 0 build-only): alloc-no-stdlib 3.0.0, alloc-stdlib 0.3.0

**`MIT OR Zlib OR Apache-2.0`** (2; 2 runtime, 0 build-only): miniz_oxide 0.8.9, miniz_oxide 0.9.1

**`Unlicense/MIT`** (2; 2 runtime, 0 build-only): same-file 1.0.6, walkdir 2.5.0

**`Zlib`** (2; 2 runtime, 0 build-only): foldhash 0.2.0, zlib-rs 0.6.8

**`(MIT OR Apache-2.0) AND Unicode-3.0`** (1; 1 runtime, 0 build-only): unicode-ident 1.0.26

**`0BSD OR MIT OR Apache-2.0`** (1; 1 runtime, 0 build-only): adler2 2.0.1

**`Apache-2.0 / MIT`** (1; 1 runtime, 0 build-only): fnv 1.0.7

**`Apache-2.0 AND MIT`** (1; 1 runtime, 0 build-only): dpi 0.1.2

**`BSD-2-Clause OR MIT OR Apache-2.0`** (1; 1 runtime, 0 build-only): mach2 0.6.0 [mac]

**`BSD-3-Clause AND MIT`** (1; 1 runtime, 0 build-only): brotli 9.0.0

**`BSD-3-Clause/MIT`** (1; 1 runtime, 0 build-only): brotli-decompressor 6.0.1

**`CC0-1.0 OR MIT-0 OR Apache-2.0`** (1; 1 runtime, 0 build-only): dunce 1.0.5

**`MIT OR Apache-2.0 OR Zlib`** (1; 1 runtime, 0 build-only): raw-window-handle 0.6.2

## Not a dependency

The seed corpus (Coder) is indexed data, not a code dependency. See `seed/README.md`.

## How to refresh

Run these after any lockfile change. Then update the tables above and recheck anything new against the compatibility rules in the summary.

```sh
# Python: installed metadata (licenses) and the runtime vs dev split (including platform-only packages)
cd services/backend && uv sync --locked
uv run python -c "import importlib.metadata as m; [print(d.name, d.version, d.metadata.get('License-Expression') or d.metadata.get('License') or [c for c in d.metadata.get_all('Classifier') or [] if c.startswith('License')]) for d in m.distributions()]"
uv tree --locked --universal          # add --no-dev for the runtime set

# npm: every lockfile entry, marked shipped or dev
node -e "const l=require('./package-lock.json').packages;for(const[k,v]of Object.entries(l))if(k.includes('node_modules/'))console.log(k.split('node_modules/').pop(),v.version,v.license,v.dev?'dev':'shipped')"

# Rust: needs cargo (CI runners have it). Repeat for each target.
cargo metadata --locked --format-version 1 --manifest-path apps/desktop/src-tauri/Cargo.toml \
  --filter-platform x86_64-pc-windows-msvc \
  | python -c "import json,sys,collections; m=json.load(sys.stdin); [print(n, l) for l, n in collections.Counter(p['license'] for p in m['packages']).most_common()]"
```

<!-- ponytail: hand-refreshed snapshot, no CI gate; add `cargo deny check licenses` + a pip/npm license check once dependencies start changing often or before the first public release. -->
