import { useEffect, useState } from "react";
import { api } from "./api";
import type { StationStatus } from "./types";
import { useApp } from "./ui";

const LINE = ["No voltage", "Line on", "Ringing"];
function duration(ms: number) {
  const minutes = Math.floor(ms / 60000);
  if (minutes < 1) return `${Math.floor(ms / 1000)} s`;
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function StationPage() {
  const { snapshot, run } = useApp();
  const { station, line } = snapshot;
  const [status, setStatus] = useState<StationStatus | null>(null);
  useEffect(() => {
    if (!station.connected) { setStatus(null); return; }
    let stopped = false;
    const load = () => api.get<{ status: StationStatus | null }>("/station")
      .then((next) => { if (!stopped) setStatus(next.status); }).catch(() => {});
    void load();
    const timer = setInterval(load, 1000);
    return () => { stopped = true; clearInterval(timer); };
  }, [station.connected]);

  return (
    <section>
      <h1>Station</h1>
      {!station.enabled && (
        <p>The Bridge runs without the station. To use the desk phone, start it with <code>redphone serve --station</code>.</p>
      )}
      {station.enabled && !station.connected && !station.virtual && (
        <p>No station found. Connect the ESP32 with a USB cable, or turn it on near the Mac for Bluetooth. The Bridge finds it without a restart.</p>
      )}
      {station.virtual && <p>The Bridge uses the virtual handset of the <a href="#/debug">debug page</a>.</p>}
      {status && (
        <>
          <dl className="facts">
            <div><dt>Handset</dt><dd>{status.handset_up ? "Lifted" : "On the cradle"}</dd></div>
            <div><dt>Line</dt><dd>{LINE[status.line] ?? status.line}</dd></div>
            <div><dt>Last key</dt><dd>{status.key || "None"}</dd></div>
            <div><dt>Running for</dt><dd>{duration(status.uptime_ms)}</dd></div>
          </dl>
          <h2>Mac audio</h2>
          {station.mac_audio ? (
            <p>
              Select <b>RedPhone Microphone</b> and <b>RedPhone Speaker</b> in Teams or another application. While the
              application uses the microphone, the lifted handset belongs to it, and agent calls wait.
              {snapshot.external && <> <b>An application uses the phone now.</b></>}
            </p>
          ) : (
            <p>To use the phone in Teams and other applications, run <code>redphone mac-audio install</code> on the Mac. Then restart the Bridge.</p>
          )}
          <h2>Tests</h2>
          <div className="row">
            <button disabled={line !== "on_hook" || station.handset_up} onClick={() => void run(() => api.post("/station/ring"))}>
              Ring for 4 seconds
            </button>
            <button disabled={!station.handset_up || line !== "off_hook"} onClick={() => void run(() => api.post("/station/sound"))}>
              Speak in the handset
            </button>
          </div>
          <p className="hint">Put the handset down for the ring test. Lift it for the voice test.</p>
          <h2>Serial link</h2>
          <table>
            <tbody>
              <tr><th>Audio packets from the Mac</th><td>{status.audio_packets}</td></tr>
              <tr><th>Lost packets</th><td>{status.lost_packets}</td></tr>
              <tr><th>Damaged packets</th><td>{status.bad_packets}</td></tr>
              <tr><th>Playback gaps</th><td>{status.underruns}</td></tr>
              <tr><th>Lost microphone blocks</th><td>{status.lost_adc_blocks}</td></tr>
            </tbody>
          </table>
          <p className="hint">The end of each sound also counts as a playback gap.</p>
        </>
      )}
    </section>
  );
}
