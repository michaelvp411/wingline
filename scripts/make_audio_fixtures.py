# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audio fixtures (TEST_PLAN §6 Level 3, spike S2): speak each fixture's final lines with
OpenAI TTS, one voice for "them" and another for "me".

    npm run audio-fixtures -- [fixture ids...]     # default: every eval/fixtures/*.json

Writes, under the gitignored eval/audio/<fixture id>/:
  clips/<event index>.wav  one 16 kHz mono 16-bit clip per final line, silence trimmed
  them.wav, me.wav         the call laid out in order, each speaker on their own track
                           (play them.wav through the speakers for a Level 3 run)
  manifest.json            per line: event index, speaker, text, start/end in the call
Clips are cached by text and voice, so re-runs only pay for changed lines. Needs
OPENAI_API_KEY (.env). Audio is never committed.
"""

import hashlib
import json
import os
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np

from wingline.env import load_env
from wingline.providers import SAMPLE_RATE, VOICE_RMS

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "eval" / "audio"
MODEL = "gpt-4o-mini-tts"
VOICES = {"them": "coral", "me": "ash"}
GAP_S = 0.5  # silence between consecutive lines
TTS_RATE = 24_000  # response_format=pcm is 24 kHz mono s16le


def tts(text: str, voice: str) -> np.ndarray:
    body = {"model": MODEL, "voice": voice, "input": text, "response_format": "pcm"}
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/speech",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return np.frombuffer(r.read(), "<i2").astype(np.float32)


def to_16k(x: np.ndarray) -> np.ndarray:
    """24 -> 16 kHz: windowed-sinc low-pass at 7.2 kHz, then linear interpolation."""
    n = np.arange(-32, 33)
    taps = np.sinc(2 * 7200 / TTS_RATE * n) * np.hamming(len(n))
    y = np.convolve(x, taps / taps.sum(), mode="same")
    return np.interp(np.arange(0, len(y) - 1, 1.5), np.arange(len(y)), y)


def trim(x: np.ndarray) -> np.ndarray:
    """Cut leading and trailing silence (10 ms windows under VOICE_RMS)."""
    w = SAMPLE_RATE // 100
    rms = [np.sqrt(np.mean(x[i : i + w] ** 2)) for i in range(0, len(x) - w + 1, w)]
    loud = [i for i, r in enumerate(rms) if r > VOICE_RMS]
    return x[loud[0] * w : (loud[-1] + 1) * w] if loud else x[:0]


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(np.clip(np.round(x), -32768, 32767).astype("<i2").tobytes())


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32)


def make(fixture: Path) -> tuple[int, float]:
    """Returns (characters sent to TTS, seconds of speech) for the cost report."""
    f = json.loads(fixture.read_text(encoding="utf-8"))
    out = OUT / f["id"]
    (out / "clips").mkdir(parents=True, exist_ok=True)
    old = out / "manifest.json"
    cached = {}
    if old.exists():
        cached = {u["key"]: u for u in json.loads(old.read_text(encoding="utf-8"))["lines"]}
    lines, clips, chars, t = [], [], 0, GAP_S
    for i, e in enumerate(f["events"]):
        if not e.get("is_final", True):
            continue
        voice = VOICES.get(e["speaker"], VOICES["them"])
        key = hashlib.sha256(f"{MODEL}|{voice}|{e['text']}".encode()).hexdigest()[:16]
        path = out / "clips" / f"{i:03d}.wav"
        if key in cached and path.exists():
            x = read_wav(path)
        else:
            x = trim(to_16k(tts(e["text"], voice)))
            write_wav(path, x)
            chars += len(e["text"])
        dur = len(x) / SAMPLE_RATE
        lines.append(dict(key=key, event_index=i, speaker=e["speaker"], text=e["text"],
                          start=round(t, 3), end=round(t + dur, 3)))  # fmt: skip
        clips.append(x)
        t += dur + GAP_S
    total = int(t * SAMPLE_RATE)
    for speaker in ("them", "me"):
        track = np.zeros(total, np.float32)
        for line, x in zip(lines, clips, strict=True):
            if line["speaker"] == speaker:
                a = int(line["start"] * SAMPLE_RATE)
                track[a : a + len(x)] = x
        write_wav(out / f"{speaker}.wav", track)
    manifest = {"fixture": f["id"], "tts_model": MODEL, "voices": VOICES, "lines": lines}
    old.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    speech = sum(ln["end"] - ln["start"] for ln in lines)
    print(f"{f['id']}: {len(lines)} lines, {speech:.0f} s speech, call {t:.0f} s, "
          f"{chars} new TTS characters -> {out}")  # fmt: skip
    return chars, speech


def main() -> None:
    load_env()
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("needs OPENAI_API_KEY in the environment or .env")
    ids = sys.argv[1:]
    paths = sorted((REPO / "eval" / "fixtures").glob("*.json"))
    paths = [p for p in paths if p.suffix == ".json" and (not ids or p.stem in ids)]
    chars = 0
    for p in paths:
        chars += make(p)[0]
    print(f"{chars} characters sent to {MODEL} this run")


if __name__ == "__main__":
    main()
