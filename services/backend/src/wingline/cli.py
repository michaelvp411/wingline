# SPDX-License-Identifier: AGPL-3.0-or-later
"""`wingline` command line.

`wingline index <sources.toml>` ingests every source into the SQLite index, embedding
only chunks it hasn't seen. `wingline search "<question>"` prints the top hits.
`wingline ask "<question>"` streams a verified answer (or an abstention) to the terminal.
`wingline live --wav call.wav` streams a WAV into /audio as if it were capture (D25) and
prints transcripts, detections and answers; it starts a backend in-process if none runs.
"""

import argparse
import asyncio
import logging
import os
import sys
import time
from pathlib import Path

from wingline.env import load_env
from wingline.ingest import Chunk, Stats, commit_sha, ingest_source, load_sources, nested_roots
from wingline.providers import provider
from wingline.retrieval import DEFAULT_DB, search, store


def index(config: Path, db_path: Path) -> None:
    sources = load_sources(config)
    chunks: list[Chunk] = []
    print(
        f"{'source':<16}{'files':>8}{'chunks':>9}{'skipped':>9}{'redacted':>10}{'parse-err':>10}{'seconds':>9}"
    )
    for s in sources:
        t0 = time.perf_counter()
        st = Stats()
        chunks.extend(ingest_source(s, nested_roots(s, sources), st))
        print(
            f"{s.name:<16}{st.files:>8}{st.chunks:>9}{len(st.skipped_secret):>9}{len(st.redacted):>10}"
            f"{len(st.parse_errors):>10}{time.perf_counter() - t0:>9.1f}"
        )
        for p in st.unreadable:
            print(f"  not UTF-8, skipped: {p}")
    t0 = time.perf_counter()
    db = store.connect(db_path)
    shas = {s.name: commit_sha(s.root) for s in sources}
    n = store.sync(db, chunks, provider("embedding"), shas)
    print(
        f"{db_path}: {n['added']} chunks embedded, {n['kept']} unchanged, "
        f"{n['removed']} removed in {time.perf_counter() - t0:.1f}s"
    )


def print_search(question: str) -> None:
    for r in search(question):
        where = r["symbol"] or " > ".join(r["heading_path"])
        line = f"{r['score']:.4f}  {r['source']}:{r['path']}:{r['start_line']}-{r['end_line']}"
        print(f"{line}  {where}" if where else line)


async def ask(question: str) -> None:
    from wingline.answer import AnswerService
    from wingline.contracts import Detection

    det = Detection(
        id="cli", trigger_event_ids=[], kind="technical_question", question_text=question,
        detected_at=0.0,
    )  # fmt: skip
    headline, n_bullets = None, 0
    async for a, final in AnswerService().answer(det):
        if a.headline != headline:
            print(("final: " if headline else "") + a.headline, flush=True)
            headline = a.headline
        for b in a.bullets[n_bullets:]:
            print(f"  - {b}", flush=True)
        n_bullets = len(a.bullets)
        if not final:
            continue
        print(f"status: {a.status}   confidence: {a.confidence}")
        for c in a.citations:
            print(f"  [{c.uri}]" + (f' "{c.quote}"' if c.quote else ""))
        if a.follow_up_question:
            print(f"follow-up: {a.follow_up_question}")
        t = a.timings
        print(
            f"ms: retrieve {t.retrieve_ms:.0f}, llm first token {t.llm_first_token_ms:.0f}, "
            f"llm total {t.llm_total_ms:.0f}, total {t.total_ms:.0f}"
        )


def read_wav(path: Path) -> bytes:
    import wave

    from wingline.providers import SAMPLE_RATE

    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            sys.exit(
                f"{path}: need 16 kHz mono 16-bit PCM; convert with\n"
                f"  ffmpeg -i {path} -ar 16000 -ac 1 -sample_fmt s16 out.wav"
            )
        return w.readframes(w.getnframes())


async def live(wav: Path, speaker: str, fast: bool, port: int, wait: float) -> None:
    """POST /live, stream the WAV to /audio in 20 ms frames (at 1x unless fast), add 2 s of
    silence so the last turn ends, wait for answers, POST /stop."""
    import json
    import urllib.error
    import urllib.request

    from websockets.asyncio.client import connect

    from wingline.providers import SAMPLE_RATE

    pcm = read_wav(wav) + b"\0" * (2 * SAMPLE_RATE * 2)
    base = f"http://127.0.0.1:{port}"

    def post(path: str) -> tuple[int, str]:
        req = urllib.request.Request(base + path, data=b"{}", method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    server = None
    try:
        await asyncio.to_thread(urllib.request.urlopen, base + "/health", timeout=2)
    except OSError:
        import uvicorn

        from wingline.app import HOST, app

        print(f"no backend on :{port}, starting one in-process", file=sys.stderr)
        server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="warning"))
        serving = asyncio.create_task(server.serve())
        while not server.started:
            if serving.done():
                serving.result()
            await asyncio.sleep(0.05)

    pending: set[str] = set()
    last = [time.monotonic()]

    def show(m: dict) -> None:
        match m["type"]:
            case "transcript" if m["event"]["is_final"]:
                e = m["event"]
                print(f"[{e['t_start']:6.1f}-{e['t_end']:6.1f} {e['speaker']}] {e['text']}")
            case "detection":
                d = m["detection"]
                pending.add(d["id"])
                print(f"  ? {d['kind']}: {d['question_text']}")
            case "answer" if m["final"]:
                a, t = m["answer"], m["answer"]["timings"]
                pending.discard(a["detection_id"])
                stt = t.get("stt_final_ms")
                print(f"  = {a['status']} ({a['confidence']}): {a['headline']}")
                for c in a["citations"]:
                    print(f"      [{c['uri']}]")
                print(
                    f"      ms: stt final {'n/a' if stt is None else f'{stt:.0f}'}, "
                    f"detect {t['detect_ms']:.0f}, retrieve {t['retrieve_ms']:.0f}, "
                    f"llm first token {t['llm_first_token_ms']:.0f}, total {t['total_ms']:.0f}"
                )
            case "error":
                print(f"  ! {m['message']}", file=sys.stderr)
            case _:
                return
        last[0] = time.monotonic()

    try:
        async with connect(f"ws://127.0.0.1:{port}/ws") as events:

            async def listen() -> None:
                async for raw in events:
                    show(json.loads(raw))

            listener = asyncio.create_task(listen())
            status, body = await asyncio.to_thread(post, "/live")
            if status != 202:
                sys.exit(f"POST /live -> {status}: {body}")
            loop = asyncio.get_running_loop()
            async with connect(f"ws://127.0.0.1:{port}/audio?speaker={speaker}") as audio:
                step, t0 = SAMPLE_RATE * 2 // 50, loop.time()  # 20 ms frames
                for i in range(0, len(pcm), step):
                    await audio.send(pcm[i : i + step])
                    ahead = t0 + (i + step) / 2 / SAMPLE_RATE - loop.time()
                    await asyncio.sleep(0 if fast else max(0.0, ahead))
            # Answers still streaming, or a detection about to fire: keep listening.
            end = time.monotonic() + wait
            while time.monotonic() < end and (pending or time.monotonic() - last[0] < 3):
                await asyncio.sleep(0.1)
            await asyncio.to_thread(post, "/stop")
            listener.cancel()
    finally:
        if server:
            server.should_exit = True
            await serving


def main(argv: list[str] | None = None) -> None:
    load_env()
    ap = argparse.ArgumentParser(prog="wingline")
    ap.add_argument("--db", type=Path, help=f"index file (default: $WINGLINE_DB or {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ix = sub.add_parser("index", help="ingest the sources in a sources.toml into the index")
    ix.add_argument("config", type=Path, help="path to sources.toml")
    se = sub.add_parser("search", help="print the top 8 chunks for a question")
    se.add_argument("question")
    sk = sub.add_parser("ask", help="answer a question from the index, with citations")
    sk.add_argument("question")
    lv = sub.add_parser("live", help="stream a WAV through a live run as if it were capture")
    lv.add_argument("--wav", type=Path, required=True, help="16 kHz mono 16-bit WAV")
    lv.add_argument("--speaker", choices=["them", "me"], default="them")
    lv.add_argument("--fast", action="store_true", help="send as fast as possible, not 1x")
    lv.add_argument("--port", type=int, default=int(os.environ.get("WINGLINE_PORT", "8765")))
    lv.add_argument("--wait", type=float, default=30.0, help="max seconds to wait for answers")
    args = ap.parse_args(argv)
    if args.db:
        os.environ["WINGLINE_DB"] = str(args.db)
    logging.basicConfig(
        level=logging.WARNING, format="%(levelname)s %(message)s", stream=sys.stderr
    )
    if args.cmd == "search":
        print_search(args.question)
        return
    if args.cmd == "ask":
        asyncio.run(ask(args.question))
        return
    if args.cmd == "live":
        asyncio.run(live(args.wav, args.speaker, args.fast, args.port, args.wait))
        return
    t0 = time.perf_counter()
    index(args.config, Path(os.environ.get("WINGLINE_DB", DEFAULT_DB)))
    print(f"done in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
