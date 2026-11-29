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

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { ...(body === undefined ? {} : { "Content-Type": "application/json" }), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event("shoploop:signed-out"));
  }
  if (!res.ok) {
    let message = `Request failed (${res.status}).`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = "Check the numbers in the form: " + data.detail.map((d: { loc: string[]; msg: string }) => `${d.loc.slice(1).join(" ")} ${d.msg}`).join("; ");
    } catch {
      /* keep the generic message */
    }
    throw new Error(message);
  }
  return res.json();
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
