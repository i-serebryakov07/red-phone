import { Mic } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { stopSpeech } from "./sound";

const MAX_SECONDS = 30;

// Browsers give the microphone only to localhost and HTTPS pages.
export const canRecord = Boolean(navigator.mediaDevices?.getUserMedia) && "MediaRecorder" in window;

interface Job { recorder?: MediaRecorder; stream?: MediaStream; send: boolean; ended: boolean }

/** A button that records while it is held. The transcript goes to `onText`. */
export function RecordButton({ onText, onError }: { onText: (text: string) => void; onError: (message: string) => void }) {
  const [phase, setPhase] = useState<"ready" | "recording" | "reading">("ready");
  const job = useRef<Job | null>(null);

  const stop = (send: boolean) => {
    const active = job.current;
    if (!active) return;
    job.current = null;
    active.send = send;
    active.ended = true;
    if (active.recorder?.state === "recording") active.recorder.stop();
    else setPhase("ready");
    active.stream?.getTracks().forEach((track) => track.stop());
  };
  useEffect(() => () => stop(false), []);

  const start = async () => {
    if (job.current || phase !== "ready") return;
    const active: Job = { send: false, ended: false };
    job.current = active;
    stopSpeech();
    setPhase("recording");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      active.stream = stream;
      if (active.ended) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const chunks: Blob[] = [];
      const recorder = new MediaRecorder(stream);
      active.recorder = recorder;
      recorder.ondataavailable = (event) => chunks.push(event.data);
      recorder.onstop = async () => {
        const blob = new Blob(chunks);
        if (!active.send || !blob.size) {
          setPhase("ready");
          return;
        }
        setPhase("reading");
        try {
          onText((await api.post<{ text: string }>("/line/transcribe", blob)).text);
        } catch (error) {
          onError((error as Error).message);
        } finally {
          setPhase("ready");
        }
      };
      recorder.start();
      setTimeout(() => { if (job.current === active) stop(true); }, MAX_SECONDS * 1000);
    } catch (error) {
      stop(false);
      onError((error as Error).name === "NotAllowedError"
        ? "The browser blocks the microphone. Allow it in the site settings."
        : (error as Error).message);
    }
  };

  const isKey = (key: string) => key === " " || key === "Enter";
  return (
    <button
      type="button" className="record" data-phase={phase} disabled={phase === "reading"}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        void start();
      }}
      onPointerUp={() => stop(true)} onPointerCancel={() => stop(false)} onBlur={() => stop(false)}
      onContextMenu={(event) => event.preventDefault()}
      onKeyDown={(event) => {
        if (!isKey(event.key)) return;
        event.preventDefault();
        if (!event.repeat) void start();
      }}
      onKeyUp={(event) => { if (isKey(event.key)) { event.preventDefault(); stop(true); } }}
    >
      <Mic aria-hidden />
      {phase === "recording" ? "Release to stop" : phase === "reading" ? "Reading your voice…" : "Hold to speak"}
    </button>
  );
}
