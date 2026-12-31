import { useEffect, useState } from "react";
import type { Snapshot } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  const raw = body instanceof Blob;
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? {} : { "Content-Type": raw ? "application/octet-stream" : "application/json" },
    body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
  }).catch(() => {
    throw new ApiError("No connection to the Bridge.", 0);
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new ApiError(typeof detail === "string" ? detail : `The Bridge returned error ${response.status}.`, response.status);
  }
  return response;
}

const json = async <T>(method: string, path: string, body?: unknown): Promise<T> => {
  const response = await request(method, path, body);
  return response.status === 204 ? (undefined as T) : response.json();
};

export const api = {
  get: <T>(path: string) => json<T>("GET", path),
  post: <T = void>(path: string, body?: unknown) => json<T>("POST", path, body),
  put: <T = void>(path: string, body: unknown) => json<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => json<T>("PATCH", path, body),
  delete: (path: string) => json<void>("DELETE", path),
  blob: async (path: string) => (await request("GET", path)).blob(),
  audio: async (path: string, body: unknown) => (await request("POST", path, body)).blob(),
};

const DELIVERY: Record<string, string> = {
  delivered: "",
  offline: "Not sent. The session does not listen to the phone. Continue in its terminal.",
  busy: "Not sent. The agent is still working.",
  stale: "Not sent. This request was already closed in the terminal.",
  unknown: "The agent did not confirm. Check the terminal before you send it again.",
};

/** Return the text for a failed delivery, or an empty string. */
export const deliveryProblem = (status: string) => DELIVERY[status] ?? `Not sent: ${status}.`;

export const socketUrl = (path: string) => `ws://${location.host}${path}`;

export type Connection = "connecting" | "online" | "offline" | "unpaired";

/** Keep the state of the Bridge. It arrives after each change. */
export function useBridge() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [local, setLocal] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const retry = () => {
      if (stopped) return;
      setConnection("offline");
      timer = setTimeout(connect, 1500);
    };
    const connect = async () => {
      try {
        const me = await api.get<{ local: boolean; allowed: boolean }>("/me");
        if (stopped) return;
        setLocal(me.local);
        if (!me.allowed) {
          setConnection("unpaired");
          return;
        }
      } catch {
        retry();
        return;
      }
      socket = new WebSocket(socketUrl("/ws/phone"));
      socket.onmessage = (message) => {
        setSnapshot(JSON.parse(message.data));
        setConnection("online");
      };
      socket.onclose = retry;
    };
    void connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket?.close();
    };
  }, [attempt]);

  return { snapshot, connection, local, reconnect: () => setAttempt((n) => n + 1) };
}
