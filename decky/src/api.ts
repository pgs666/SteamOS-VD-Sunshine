import { callable } from "@decky/api";
import { useCallback, useEffect, useRef, useState } from "react";

export type Session = "off" | "idle" | "streaming" | "paused" | "unknown";

export interface Port {
  card: string;
  driver: string;
  port: string;
  id: string;
  connected: boolean;
  enabled: boolean;
  power: string;
  force: string;
  override: number | null;
  available: boolean;
  mode: string;
}

export interface Snapshot {
  state: Session;
  installed: boolean;
  virtual: boolean;
  timing: string;
  active: boolean;
  restoring: boolean;
  screen: Port | null;
  ports: Port[];
  port: string;
  scope: {
    steam: string;
    game: string;
    window: string;
    hdr: number | null;
    supportsHdr: number | null;
    composite: number | null;
  };
  stream: {
    encoder?: string;
    color?: string;
    bits?: string;
    capture?: string;
    connector?: string;
    bitrate?: string;
    minimum?: string;
    fbErrors?: number;
  };
  composition: boolean;
  backup: boolean;
  pending: boolean;
  version: string;
}

export interface Setting {
  key: string;
  title: string;
  hint: string;
  default: string;
  explicit: boolean;
  value: string;
  kind: "switch" | "choice" | "number" | "text";
  options?: Record<string, string>;
  low?: number;
  high?: number;
}

export interface Settings {
  items: Setting[];
  revision: string;
}

export interface Diagnostics {
  checks: { title: string; ok: boolean; message: string }[];
  details: Record<string, string>;
  status: Snapshot;
}

export interface Metrics {
  time: number;
  links: {
    name: string;
    speed: number | null;
    mtu: number | null;
    tx_bytes: number | null;
    rx_bytes: number | null;
    tx_errors: number | null;
    rx_errors: number | null;
    tx_dropped: number | null;
    rx_dropped: number | null;
  }[];
  cards: {
    name: string;
    driver: string;
    gpu?: number | null;
    memory?: number | null;
    energy?: number | null;
    power?: number | null;
    clocks?: number[];
    fans?: number[];
  }[];
}

export interface WebInfo {
  ip: string | null;
  valid: boolean | null;
  editing_ready: boolean;
}

export interface AppList {
  items: { name: string; hooks: boolean; desktop: boolean }[];
  revision: string;
}

export interface Versions {
  current_version: string | null;
  update_version: string | null;
  update_available: boolean;
}

export interface Client {
  uuid: string;
  name: string;
  enabled: boolean;
}

export interface Pairing {
  id: string;
  name: string;
  address: string;
}

type Args = Record<string, unknown>;
type Reply = { ok: true; data: unknown } | { ok: false; error: string };
const callPanel = callable<[string, Args], Reply>("panel");

export async function request<T>(operation: string, args: Args = {}): Promise<T> {
  const reply = await callPanel(operation, args).catch(() => {
    throw new Error("无法连接 Decky 后端，请稍后重试。");
  });
  if (!reply?.ok) throw new Error(reply?.error || "服务暂时不可用。");
  return reply.data as T;
}

// Poll only while the relevant surface is visible. A slow API call never
// queues another interval, and a closed or replaced page drops late replies.
export function useQuery<T>(operation: string, args: Args = {}, interval = 0, enabled = true) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [generation, setGeneration] = useState(0);
  const refresh = useCallback(() => setGeneration(n => n + 1), []);
  const encoded = JSON.stringify(args);
  useEffect(() => {
    setData(undefined);
    setError("");
  }, [operation, encoded]);
  useEffect(() => {
    if (!enabled) return;
    let closed = false;
    let timer: number | undefined;
    const poll = async () => {
      setLoading(true);
      try {
        const result = await request<T>(operation, JSON.parse(encoded));
        if (!closed) {
          setData(result);
          setError("");
        }
      } catch (e) {
        if (!closed) setError((e as Error).message);
      } finally {
        if (!closed) {
          setLoading(false);
          if (interval) timer = window.setTimeout(poll, interval);
        }
      }
    };
    void poll();
    return () => {
      closed = true;
      window.clearTimeout(timer);
    };
  }, [operation, encoded, interval, enabled, generation]);
  return { data, loading, error, refresh };
}

export function useAction(refresh?: () => void) {
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  async function run(operation: string, args: Args = {}) {
    if (pending.current) return false;
    pending.current = true;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const text = await request<string>(operation, args);
      setMessage(text);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      pending.current = false;
      setBusy(false);
      refresh?.();
    }
  }
  return { run, busy, error, message };
}

export function idle(snapshot: Snapshot) {
  return snapshot.state === "off" || snapshot.state === "idle";
}

export const sessionLabels: Record<Session, string> = {
  idle: "等待连接", off: "已停止", streaming: "串流中", paused: "等待续连", unknown: "正在启动或无响应",
};
