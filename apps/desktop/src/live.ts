// SPDX-License-Identifier: AGPL-3.0-or-later
// Live listening: device choice and the start/stop sequence shared by the backend (POST /live,
// POST /stop) and the Tauri capture layer (start_capture, stop_capture). Pure apart from the
// injected deps, with no runtime imports, so `node --test` can run it (test/live.test.ts).

export interface AudioDevice {
  id: string;
  name: string;
  is_default: boolean;
}
export interface DeviceList {
  inputs: AudioDevice[];
  outputs: AudioDevice[];
}
/** Device ids, or null for "None". At least one must be set to start. */
export interface DeviceChoice {
  mic: string | null;
  system: string | null;
}
/** Tauri event `capture-state`, sent on change and ~10x/s while capturing. */
export interface CaptureState {
  capturing: boolean;
  me_level: number;
  them_level: number;
  error: string | null;
}

/** The audio side: Tauri commands in the desktop app, a fake in mock mode. */
export interface Capture {
  listDevices(): Promise<DeviceList>;
  start(choice: DeviceChoice): Promise<void>;
  stop(): Promise<void>;
  /** Subscribes to capture-state; returns an unsubscribe function. */
  onState(cb: (s: CaptureState) => void): () => void;
}

export const BOTH_NONE = "Pick a microphone or their audio (or both) to listen.";

const STORE_KEY = "wingline.devices";

/** Saved choice if its devices still exist, else the defaults. "None" (null) is remembered too. */
export function chooseDevices(list: DeviceList, saved: Partial<DeviceChoice> | null): DeviceChoice {
  const pick = (devs: AudioDevice[], want: string | null | undefined) => {
    if (want === null) return null;
    if (want && devs.some((d) => d.id === want)) return want;
    return (devs.find((d) => d.is_default) ?? devs[0])?.id ?? null;
  };
  return { mic: pick(list.inputs, saved?.mic), system: pick(list.outputs, saved?.system) };
}

export function loadChoice(): Partial<DeviceChoice> | null {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY) ?? "null");
  } catch {
    return null;
  }
}

export function saveChoice(c: DeviceChoice): void {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(c));
  } catch {
    // private window or blocked storage: the choice just isn't remembered
  }
}

/** Turns a failed POST /live into a sentence a person can act on. */
export function liveError(e: unknown): string {
  const s = String(e instanceof Error ? e.message : e);
  if (/HTTP 409/.test(s)) return "A call is already running. Stop it before listening.";
  if (/fetch|network|Failed to/i.test(s)) return "Backend unreachable. Start it with: npm run backend.";
  return s;
}

/** Backend run first (so no audio is captured with nowhere to go), then capture. */
export async function startLive(postLive: () => Promise<void>, stopRun: () => Promise<void>, capture: Capture, c: DeviceChoice) {
  if (c.mic === null && c.system === null) throw new Error(BOTH_NONE);
  try {
    await postLive();
  } catch (e) {
    throw new Error(liveError(e));
  }
  try {
    await capture.start(c);
  } catch (e) {
    await stopRun().catch(() => {}); // don't leave a live run with no audio behind
    throw e;
  }
}

/** Capture off first (the privacy-relevant part), then the backend run; both run even if one fails. */
export async function stopLive(stopRun: () => Promise<void>, capture: Capture) {
  let err: unknown = null;
  await capture.stop().catch((e) => (err = e));
  await stopRun().catch((e) => (err ??= e));
  if (err) throw err;
}
