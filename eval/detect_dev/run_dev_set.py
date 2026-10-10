# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run the detector on the dev set (issue #14, decision D20). Not the eval harness (#18).

    WINGLINE_LLM=anthropic uv run --directory services/backend \\
      python ../../eval/detect_dev/run_dev_set.py --rounds 2

Reports stage-2 latency (every LLM call, wall time) and precision/recall, counting any
Detection on an item as positive and labels technical_question/buying_signal as positive.
"""

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

from wingline.contracts import TranscriptEvent
from wingline.detect import Detector
from wingline.env import load_env
from wingline.providers import provider


class Timed:
    def __init__(self, llm) -> None:
        self.llm, self.ms = llm, []

    async def stream(self, **kw):
        t0 = time.perf_counter()
        async for p in self.llm.stream(**kw):
            yield p
        self.ms.append((time.perf_counter() - t0) * 1000)


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(q * (len(xs) - 1)))]


async def run_item(det: Detector, item: dict):
    t = 0.0
    for i, (speaker, text) in enumerate(item["context"]):
        det.history.append(TranscriptEvent(
            id=f"c{i}", t_start=t, t_end=t + 2, speaker=speaker, text=text,
            is_final=True, source="replay",
        ))  # fmt: skip
        t += 2.5
    out = []
    for i, text in enumerate(item["turn"]):
        e = TranscriptEvent(
            id=f"u{i}", t_start=t, t_end=t + 2, speaker="them", text=text,
            is_final=True, source="replay",
        )  # fmt: skip
        out += await det.detect(e)
        t += 2.3  # a 0.3s gap: split turns continue inside the silence window
    out += await det.flush()
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=1)
    args = ap.parse_args()
    load_env()
    items = json.loads((Path(__file__).parent / "dev_set.json").read_text())["items"]
    llm = Timed(provider("llm", role="detect"))
    tp = fp = fn = tn = kind_ok = 0
    for r in range(args.rounds):
        for item in items:
            dets = await run_item(Detector(llm), item)
            pos = item["label"] != "none"
            if dets and pos:
                tp += 1
                kind_ok += dets[-1].kind == item["label"]
            fp += bool(dets) and not pos
            fn += pos and not dets
            tn += not pos and not dets
            if r == 0:
                got = f"{dets[-1].kind}: {dets[-1].question_text}" if dets else "-"
                mark = "ok" if bool(dets) == pos else "MISS" if pos else "FALSE+"
                print(f"{item['id']:<4} {mark:<6} {llm.ms[-1] if dets else 0:5.0f}ms {got}")
    ms = llm.ms
    print(f"\nitems x rounds: {len(items)} x {args.rounds}; stage-2 calls: {len(ms)}")
    print(
        f"stage-2 ms p50 {pct(ms, 0.5):.0f}  p95 {pct(ms, 0.95):.0f}  "
        f"mean {statistics.mean(ms):.0f}  max {max(ms):.0f}"
    )
    print(
        f"precision {tp / max(1, tp + fp):.3f} ({tp}/{tp + fp})  "
        f"recall {tp / max(1, tp + fn):.3f} ({tp}/{tp + fn})  "
        f"kind correct on TPs {kind_ok}/{tp}  TN {tn}"
    )


if __name__ == "__main__":
    asyncio.run(main())
