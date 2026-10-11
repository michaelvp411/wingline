# SPDX-License-Identifier: AGPL-3.0-or-later
"""S2 STT spike (SPEC §7, §12.2; issue #21; result in docs/decisions.md D25).

Streams each fixture's "them" lines (TTS clips from scripts/make_audio_fixtures.py,
joined with GAP_S of silence) through OpenAISTT at 1x, as live capture would, with
every config in parallel on the same audio. Per config:

- finalization latency: for each reference line, the first final whose span reaches the
  line's end (t_end >= end - 0.25 s); latency = audio sent when it arrived - line end.
  This is end of speech -> final received, VAD silence wait included (SPEC budget 0.6 s).
- WER of all finals against the fixture text (lowercase, punctuation dropped, word-level
  edit distance summed over fixtures).

    npm run audio-fixtures               # once; needs OPENAI_API_KEY
    uv run --directory services/backend python ../../eval/spikes/s2_stt.py \\
        --configs gpt-live-transcribe gpt-realtime-whisper gpt-transcribe

A config is model[:silence_ms[:delay]]. Raw results go to eval/audio/s2-results.json.
"""

import argparse
import asyncio
import json
import logging
import re
import statistics
import time
import wave
from pathlib import Path

from wingline.env import load_env
from wingline.providers import SAMPLE_RATE, AudioFrame
from wingline.providers.stt_openai import OpenAISTT

REPO = Path(__file__).resolve().parents[2]
AUDIO = REPO / "eval" / "audio"
GAP_S = 1.5  # silence between "them" lines; long enough for any VAD to end the turn
LEAD_S = 0.5
FRAME = SAMPLE_RATE * 2 // 50  # 20 ms
PRICE_PER_MIN = {"gpt-live-transcribe": 0.017, "gpt-realtime-whisper": 0.017,
                 "gpt-transcribe": 0.0045, "gpt-4o-transcribe": 0.006,
                 "gpt-4o-mini-transcribe": 0.003}  # fmt: skip  # docs pricing page, 2026-10-11


def words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("’", "'")).split()


def edits(ref: list[str], hyp: list[str]) -> int:
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[-1]


def them_track(fixture: str) -> tuple[bytes, list[dict]]:
    """The fixture's "them" clips joined by GAP_S; returns pcm and lines with start/end."""
    manifest = json.loads((AUDIO / fixture / "manifest.json").read_text(encoding="utf-8"))
    pcm, lines, t = bytearray(b"\0" * int(LEAD_S * SAMPLE_RATE) * 2), [], LEAD_S
    for ln in manifest["lines"]:
        if ln["speaker"] != "them":
            continue
        with wave.open(str(AUDIO / fixture / "clips" / f"{ln['event_index']:03d}.wav")) as w:
            clip = w.readframes(w.getnframes())
        dur = len(clip) / 2 / SAMPLE_RATE
        lines.append({"text": ln["text"], "start": t, "end": t + dur})
        pcm += clip + b"\0" * int(GAP_S * SAMPLE_RATE) * 2
        t += dur + GAP_S
    return bytes(pcm), lines


async def run_config(cfg: str, pcm: bytes, sent: list[float]) -> list[dict]:
    model, _, rest = cfg.partition(":")
    silence, _, delay = rest.partition(":")
    stt = OpenAISTT(model=model, silence_ms=int(silence) if silence else None, delay=delay or None)

    async def audio():
        for i in range(0, len(pcm), FRAME):
            while sent[0] < (i + FRAME) / 2 / SAMPLE_RATE:  # paced by the shared clock
                await asyncio.sleep(0.005)
            yield AudioFrame("them", i / 2 / SAMPLE_RATE, pcm[i : i + FRAME])

    out = []
    async for e in stt.transcribe(audio()):
        if e.is_final:
            out.append({"text": e.text, "t_start": e.t_start, "t_end": e.t_end,
                        "arrived": sent[0]})  # fmt: skip
    return out


async def run_fixture(fixture: str, configs: list[str]) -> dict:
    pcm, lines = them_track(fixture)
    sent = [0.0]  # seconds of audio released so far (1x wall clock), shared by configs

    async def pace():
        t0 = time.monotonic()
        while sent[0] < len(pcm) / 2 / SAMPLE_RATE:
            sent[0] = time.monotonic() - t0
            await asyncio.sleep(0.005)
        while True:  # keep the clock running while the last finals arrive
            sent[0] = time.monotonic() - t0
            await asyncio.sleep(0.005)

    pacer = asyncio.create_task(pace())
    try:
        finals = await asyncio.gather(*(run_config(c, pcm, sent) for c in configs))
    finally:
        pacer.cancel()
    return {"lines": lines, "audio_s": len(pcm) / 2 / SAMPLE_RATE,
            "finals": dict(zip(configs, finals, strict=True))}  # fmt: skip


def score(results: dict[str, dict], cfg: str) -> dict:
    lat, missed, err, n_words = [], 0, 0, 0
    for r in results.values():
        finals = r["finals"][cfg]
        for ln in r["lines"]:
            hit = next((f for f in finals if f["t_end"] >= ln["end"] - 0.25
                        and f["t_start"] < ln["end"]), None)  # fmt: skip
            if hit is None:
                missed += 1
            else:
                lat.append(hit["arrived"] - ln["end"])
        ref = [w for ln in r["lines"] for w in words(ln["text"])]
        hyp = [w for f in finals for w in words(f["text"])]
        err, n_words = err + edits(ref, hyp), n_words + len(ref)
    nan = float("nan")
    q = statistics.quantiles(lat, n=20, method="inclusive") if len(lat) > 1 else [nan] * 19
    return {"n": len(lat), "missed": missed, "p50": statistics.median(lat) if lat else nan,
            "p95": q[18], "max": max(lat, default=nan), "wer": err / n_words,
            "words": n_words}  # fmt: skip


def main() -> None:
    load_env()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="+", default=["gpt-live-transcribe"])
    ap.add_argument("--fixtures", nargs="+", default=None)
    args = ap.parse_args()
    calls = [p.name for p in AUDIO.iterdir() if (p / "manifest.json").exists()]
    fixtures = args.fixtures or sorted(c for c in calls if c != "sample-00-demo")
    results = {}
    for f in fixtures:
        print(f"{f}: streaming at 1x ...", flush=True)
        results[f] = asyncio.run(run_fixture(f, args.configs))
    (AUDIO / "s2-results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    minutes = sum(r["audio_s"] for r in results.values()) / 60
    print(f"\n{len(fixtures)} fixtures, {minutes:.1f} min of audio per config\n")
    print(
        "| Config | lines | missed | final p50 s | final p95 s | max s | WER | cost $ (at most) |"
    )
    print("|---|---|---|---|---|---|---|---|")
    for cfg in args.configs:
        s = score(results, cfg)
        cost = PRICE_PER_MIN.get(cfg.split(":")[0], float("nan")) * minutes
        print(f"| {cfg} | {s['n']} | {s['missed']} | {s['p50']:.2f} | {s['p95']:.2f} | "
              f"{s['max']:.2f} | {s['wer']:.1%} ({s['words']} words) | {cost:.2f} |")  # fmt: skip


if __name__ == "__main__":
    main()
