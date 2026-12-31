import { useEffect, useRef, useState } from "react";
import { socketUrl } from "./api";
import { useApp } from "./ui";

const RATE = 16000;
const FIGURES = ["The agent", "Claude", "Codex"];
const KEYS = [..."123456789*0#"];

interface Phone { hook: (up: boolean) => void; key: (key: string) => void; close: () => void }

/** Connect to the Bridge as the station does: sound, keys and the display. */
function connect(onScreen: (rows: string[]) => void, onClose: (taken: boolean) => void, onError: (message: string) => void): Phone {
  const socket = new WebSocket(socketUrl("/ws/debug/handset"));
  socket.binaryType = "arraybuffer";
  let context: AudioContext | undefined;
  let stream: MediaStream | undefined;
  let dial: OscillatorNode | undefined;
  let sources: AudioBufferSourceNode[] = [];
  let nextId = 0;
  let end = 0;
  let up = false;

  const send = (message: object) => { if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message)); };
  const silence = () => { sources.forEach((source) => { source.onended = null; source.stop(); }); sources = []; end = 0; };
  const setTone = (on: boolean) => {
    dial?.stop();
    dial = undefined;
    if (!on || !context || !up) return;
    const gain = new GainNode(context, { gain: 0.06 });
    dial = new OscillatorNode(context, { frequency: 425 });
    dial.connect(gain).connect(context.destination);
    dial.start();
  };
  const play = (data: ArrayBuffer, id: number) => {
    const samples = Float32Array.from(new Int16Array(data), (sample) => sample / 32768);
    if (!context || !up || !samples.length) return send({ type: "played", id });
    const buffer = context.createBuffer(1, samples.length, RATE);
    buffer.copyToChannel(samples, 0);
    const source = new AudioBufferSourceNode(context, { buffer });
    source.connect(context.destination);
    end = Math.max(end, context.currentTime + 0.05);
    source.start(end);
    end += buffer.duration;
    source.onended = () => { sources = sources.filter((item) => item !== source); send({ type: "played", id }); };
    sources.push(source);
  };
  socket.onmessage = ({ data }) => {
    if (data instanceof ArrayBuffer) return play(data, nextId);
    const message = JSON.parse(data);
    if (message.type === "play") nextId = message.id;
    else if (message.type === "stop") silence();
    else if (message.type === "line") setTone(message.tone === 1);
    else if (message.type === "screen") {
      onScreen([message.rows[0], message.waits ? `${FIGURES[message.agent]} works…` : message.rows[1]]);
    }
  };
  socket.onclose = ({ code }) => onClose(code === 4409);

  const microphone = async () => {
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: false },
      });
      if (!context || !up) return stream.getTracks().forEach((track) => track.stop());
      await context.audioWorklet.addModule("/capture.js");
      const capture = new AudioWorkletNode(context, "capture");
      capture.port.onmessage = ({ data }) => { if (up && socket.readyState === WebSocket.OPEN) socket.send(data); };
      context.createMediaStreamSource(stream).connect(capture);
    } catch (error) {
      onError(`No microphone: ${(error as Error).message}`);
    }
  };
  const down = () => {
    up = false;
    silence();
    setTone(false);
    stream?.getTracks().forEach((track) => track.stop());
    void context?.close();
    context = stream = undefined;
  };
  return {
    hook(next) {
      if (next) {
        up = true;
        context = new AudioContext({ sampleRate: RATE });
        void context.resume();
        void microphone();
      } else down();
      send({ type: "hook", up: next });
    },
    key(key) {
      setTone(false); // The station also stops the dial tone at the first key.
      send({ type: "key", key });
    },
    close() { socket.onclose = null; down(); socket.close(); },
  };
}

/** A handset in the browser. It uses the same path as the VEF. */
export function VirtualHandset() {
  const { snapshot, notify } = useApp();
  const [screen, setScreen] = useState(["", ""]);
  const [taken, setTaken] = useState(false);
  const [up, setUp] = useState(false);
  const phone = useRef<Phone | null>(null);
  useEffect(() => {
    phone.current = connect(setScreen, (busy) => { setTaken(busy); setUp(false); }, notify);
    return () => phone.current?.close();
  }, []);
  const hook = () => { phone.current?.hook(!up); setUp(!up); };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!up || event.repeat || event.metaKey || event.ctrlKey || event.altKey) return;
      if ((event.target as HTMLElement).closest("input, select, textarea")) return;
      if (KEYS.includes(event.key)) phone.current?.key(event.key);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [up]);
  if (taken) return <p className="notice">Another page uses the virtual handset. Close that page and reload this one.</p>;
  const ringing = snapshot.line === "ringing";
  return (
    <div className="virtual">
      <div className="lcd" aria-live="polite">
        <span>{screen[0].trim() || (ringing ? "Ringing" : "RedPhone")}</span><span>{screen[1].trim() || "\u00a0"}</span>
      </div>
      <div className="keypad">
        {KEYS.map((key) => <button key={key} disabled={!up} onClick={() => phone.current?.key(key)}>{key}</button>)}
      </div>
      <button className={up ? "" : "primary"} data-ringing={ringing} onClick={hook}>
        {up ? "Put the handset down" : "Lift the handset"}
      </button>
    </div>
  );
}
