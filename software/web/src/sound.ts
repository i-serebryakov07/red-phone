import { useEffect, useRef, useSyncExternalStore } from "react";
import { api } from "./api";
import type { Snapshot } from "./types";

// Each browser keeps these two choices. The VEF rings on its own.
const listeners = new Set<() => void>();
const memory: Record<string, boolean> = {};

function read(key: string) {
  try {
    return localStorage.getItem(key) !== "off";
  } catch {
    return memory[key] ?? true;
  }
}

export function useDeviceSwitch(key: "ring" | "speech"): [boolean, (on: boolean) => void] {
  const value = useSyncExternalStore((changed) => {
    listeners.add(changed);
    return () => listeners.delete(changed);
  }, () => read(key));
  return [value, (on) => {
    memory[key] = on;
    try {
      localStorage.setItem(key, on ? "on" : "off");
    } catch { /* Private mode. The memory has the value. */ }
    listeners.forEach((changed) => changed());
  }];
}

let context: AudioContext | undefined;
const player = new Audio();

/** Browsers allow sound only after a tap or a key press. */
export function unlockSound() {
  const unlock = () => {
    context ??= new AudioContext();
    if (context.state !== "running") void context.resume().catch(() => {});
  };
  addEventListener("pointerdown", unlock);
  addEventListener("keydown", unlock);
}

function tone(frequency: number, offset: number, length: number, volume = 0.08, type: OscillatorType = "triangle") {
  if (context?.state !== "running") return;
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  const start = context.currentTime + offset;
  oscillator.type = type;
  oscillator.frequency.value = frequency;
  gain.gain.setValueAtTime(volume, start);
  gain.gain.exponentialRampToValueAtTime(0.001, start + length);
  oscillator.connect(gain).connect(context.destination);
  oscillator.start(start);
  oscillator.stop(start + length);
}

const ring = () => { tone(440, 0, 0.2); tone(440, 0.27, 0.2); };
const otherCall = () => { tone(880, 0, 0.08, 0.05); tone(880, 0.14, 0.08, 0.05); };

export async function play(source: string, loop = false, start = 0) {
  player.src = source;
  player.loop = loop;
  player.currentTime = start;
  await player.play().catch((error: Error) => {
    if (error.name !== "AbortError") throw new Error("The browser could not play the speech.");
  });
}

export function stopSpeech() {
  player.pause();
}

/** The waiting music. A Blob permits a start in the middle. */
export const holdMusic = async (name = "") => URL.createObjectURL(await api.blob(`/hold${name && `?name=${name}`}`));

export const eventAudio = (id: string) => `/api/events/${id}/audio`;

/** Ring, play the waiting music, signal other calls, and read events aloud. `mine` is true if this browser picked up. */
export function useCallSounds(snapshot: Snapshot | null, online: boolean, mine: boolean) {
  const [ringOn] = useDeviceSwitch("ring");
  const [speechOn] = useDeviceSwitch("speech");
  const others = useRef(0);
  const position = useRef(0);
  const ringing = online && ringOn && snapshot?.line === "ringing";
  useEffect(() => {
    if (!ringing) return;
    ring();
    const timer = setInterval(ring, 1500);
    return () => clearInterval(timer);
  }, [ringing]);

  const working = online && mine && speechOn && snapshot?.line === "off_hook"
    && snapshot.session?.state === "working" && !snapshot.current;
  useEffect(() => {
    if (!working) return;
    // A short wait has no music. The next wait continues at the same position.
    let source = "";
    let stopped = false;
    const timer = setTimeout(async () => {
      const music = await holdMusic().catch(() => "");
      if (stopped) return URL.revokeObjectURL(music);
      source = music;
      if (source) void play(source, true, position.current).catch(() => {});
    }, 1000);
    return () => {
      stopped = true;
      clearTimeout(timer);
      if (!source) return;
      position.current = player.currentTime;
      stopSpeech();
      URL.revokeObjectURL(source);
    };
  }, [working]);

  const waiting = snapshot?.others_waiting ?? 0;
  useEffect(() => {
    if (waiting > others.current && mine && speechOn) otherCall();
    others.current = waiting;
  }, [waiting, mine, speechOn]);

  const current = mine && speechOn && snapshot?.current?.speech_state === "ready" ? snapshot.current.id : null;
  useEffect(() => {
    if (!current) return;
    void play(eventAudio(current)).catch(() => {});
    return stopSpeech;
  }, [current]);
}
