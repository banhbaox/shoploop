import { useEffect, useState } from "react";

export type User = { id: number; email: string; name: string; role: "estimator" | "manager" };

const KEY = "shoploop.session";
let token: string | null = null;

export function loadSession(): User | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const s = JSON.parse(raw);
    token = s.token;
    return s.user;
  } catch {
    return null;
  }
}

export function saveSession(t: string, user: User) {
  token = t;
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ token: t, user }));
  } catch {
    /* private window: stay signed in for this page load only */
  }
}

export function clearSession() {
  token = null;
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* nothing stored */
  }
}

/** True in the no-server build, where the backend runs inside the page. */
export const STATIC = import.meta.env.VITE_STATIC === "1";

/** In the no-server build: load Python into the page. Resolves when it is ready. */
export const startBackend = () => import("./pyBackend").then((m) => m.ready());

async function send(path: string, body?: unknown): Promise<{ status: number; data: unknown }> {
  const method = body === undefined ? "GET" : "POST";
  if (STATIC) return (await import("./pyBackend")).call(method, path, body, token);
  const res = await fetch(`/api${path}`, {
    method,
    headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return { status: res.status, data: await res.json().catch(() => null) };
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const { status, data } = await send(path, body);
  if (status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event("shoploop:signed-out"));
  }
  if (status >= 400) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${status}).`);
  }
  return data as T;
}

/** Load a GET endpoint. `reload` fetches it again. */
export function useApi<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    api<T>(path)
      .then((d) => live && (setData(d), setError(null)))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [path, tick]);
  return { data, error, reload: () => setTick((t) => t + 1) };
}
