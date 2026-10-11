// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from "node:assert/strict";
import { test } from "node:test";
import { BOTH_NONE, type Capture, type DeviceChoice, chooseDevices, startLive, stopLive } from "../src/live.ts";

/** Records every backend call and capture command, in order, like a fake invoke + fake backend. */
function fakes(opts: { liveStatus?: number; startFails?: boolean; captureStopFails?: boolean } = {}) {
  const calls: string[] = [];
  const postLive = async () => {
    calls.push("POST /live");
    if (opts.liveStatus) throw new Error(`POST /live: HTTP ${opts.liveStatus}`);
  };
  const postStop = async () => void calls.push("POST /stop");
  const capture: Capture = {
    listDevices: async () => ({ inputs: [], outputs: [] }),
    start: async (c) => {
      calls.push(`start_capture ${JSON.stringify(c)}`);
      if (opts.startFails) throw new Error("Screen recording permission denied");
    },
    stop: async () => {
      calls.push("stop_capture");
      if (opts.captureStopFails) throw new Error("no capture running");
    },
    onState: () => () => {},
  };
  return { calls, postLive, postStop, capture };
}
const both: DeviceChoice = { mic: "mic-1", system: "system" };

test("start posts /live before starting capture with the chosen devices", async () => {
  const f = fakes();
  await startLive(f.postLive, f.postStop, f.capture, both);
  assert.deepEqual(f.calls, ["POST /live", 'start_capture {"mic":"mic-1","system":"system"}']);
});

test("stop ends capture first, then the backend run", async () => {
  const f = fakes();
  await stopLive(f.postStop, f.capture);
  assert.deepEqual(f.calls, ["stop_capture", "POST /stop"]);
});

test("stop still posts /stop when stop_capture fails, and reports the failure", async () => {
  const f = fakes({ captureStopFails: true });
  await assert.rejects(stopLive(f.postStop, f.capture), /no capture running/);
  assert.deepEqual(f.calls, ["stop_capture", "POST /stop"]);
});

test("both None is refused before anything is called", async () => {
  const f = fakes();
  await assert.rejects(startLive(f.postLive, f.postStop, f.capture, { mic: null, system: null }), { message: BOTH_NONE });
  assert.deepEqual(f.calls, []);
});

test("one side None is allowed", async () => {
  const f = fakes();
  await startLive(f.postLive, f.postStop, f.capture, { mic: null, system: "system" });
  assert.deepEqual(f.calls, ["POST /live", 'start_capture {"mic":null,"system":"system"}']);
});

test("a 409 (run already active) is explained and capture never starts", async () => {
  const f = fakes({ liveStatus: 409 });
  await assert.rejects(startLive(f.postLive, f.postStop, f.capture, both), /already running/);
  assert.deepEqual(f.calls, ["POST /live"]);
});

test("a missing backend is explained", async () => {
  const f = fakes();
  const down = async () => {
    throw new TypeError("Failed to fetch");
  };
  await assert.rejects(startLive(down, f.postStop, f.capture, both), /Backend unreachable/);
  assert.deepEqual(f.calls, []);
});

test("if capture fails to start, the live run is stopped and the error surfaces", async () => {
  const f = fakes({ startFails: true });
  await assert.rejects(startLive(f.postLive, f.postStop, f.capture, both), /permission denied/);
  assert.deepEqual(f.calls, ["POST /live", 'start_capture {"mic":"mic-1","system":"system"}', "POST /stop"]);
});

test("device choice: defaults, remembered ids, remembered None, vanished devices", () => {
  const list = {
    inputs: [
      { id: "a", name: "A", is_default: false },
      { id: "b", name: "B", is_default: true },
    ],
    outputs: [{ id: "system", name: "System audio", is_default: true }],
  };
  assert.deepEqual(chooseDevices(list, null), { mic: "b", system: "system" });
  assert.deepEqual(chooseDevices(list, { mic: "a", system: null }), { mic: "a", system: null });
  assert.deepEqual(chooseDevices(list, { mic: "unplugged" }), { mic: "b", system: "system" });
  assert.deepEqual(chooseDevices({ inputs: [], outputs: [] }, null), { mic: null, system: null });
});
