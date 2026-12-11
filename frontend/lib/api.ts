"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(public status: number, message: string, public requestId?: string) {
    super(message);
  }
}

function messageFrom(body: unknown, status: number): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg); // FastAPI validation errors
  return status >= 500 ? "Something went wrong on our side" : `Request failed (${status})`;
}

/** Calls the same-origin proxy. Tokens are attached server-side from httpOnly cookies. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.method && init.method !== "GET") headers.set("x-tl-csrf", "1");
  if (init.body && !(init.body instanceof FormData) && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  const r = await fetch(`/api/v1${path}`, { ...init, headers, credentials: "same-origin" });
  if (r.status === 401) {
    window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname)}`);
    throw new ApiError(401, "Your session has ended");
  }
  if (r.status === 204) return undefined as T;
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new ApiError(r.status, messageFrom(body, r.status), r.headers.get("x-request-id") ?? undefined);
  return body as T;
}

/** Minimal data hook: load, reload, and keep polling while `poll(data)` returns true.
 *  `reload()` restarts polling, e.g. right after an upload. */
export function useApi<T>(path: string | null, poll?: (data: T) => boolean, intervalMs = 2000) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<ApiError | undefined>();
  const [loading, setLoading] = useState(!!path);
  const [version, setVersion] = useState(0);
  const pollRef = useRef(poll);
  pollRef.current = poll;

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      setData(d);
      setError(undefined);
      return d;
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "Network error"));
    } finally {
      setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const tick = async () => {
      const d = await load();
      if (!stopped && d !== undefined && pollRef.current?.(d)) timer = setTimeout(tick, intervalMs);
    };
    tick();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
    };
  }, [load, intervalMs, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { data, error, loading, reload, setData };
}
