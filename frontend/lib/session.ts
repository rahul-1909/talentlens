// Server-only: token cookies and the backend URL. Tokens live in httpOnly cookies, so
// browser JavaScript (and any XSS) can never read them.
import "server-only";

export const ACCESS_COOKIE = "tl_at";
export const REFRESH_COOKIE = "tl_rt";
// Not a credential: only tells page routes "a session may exist" (the refresh cookie is
// scoped to /api and never reaches them). Real checks happen at the API on every call.
export const SESSION_MARKER = "tl_s";
export const API_URL = (process.env.TL_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

const secure = process.env.NODE_ENV === "production";

export function accessCookie(token: string, maxAge: number) {
  return { name: ACCESS_COOKIE, value: token, httpOnly: true, secure, sameSite: "strict" as const, path: "/", maxAge };
}

export function refreshCookie(token: string) {
  // Only sent to this app's /api routes, never with page loads.
  return { name: REFRESH_COOKIE, value: token, httpOnly: true, secure, sameSite: "strict" as const, path: "/api", maxAge: 7 * 24 * 3600 };
}

export function sessionMarker() {
  return { name: SESSION_MARKER, value: "1", httpOnly: true, secure, sameSite: "strict" as const, path: "/", maxAge: 7 * 24 * 3600 };
}

export type Tokens = { access_token: string; refresh_token: string; expires_in: number };

export async function refreshTokens(refreshToken: string): Promise<Tokens | null> {
  const r = await fetch(`${API_URL}/api/v1/auth/refresh`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
    cache: "no-store",
  });
  return r.ok ? ((await r.json()) as Tokens) : null;
}

/** Same-origin check for state-changing requests (defence in depth on top of SameSite). */
// The client's IP from X-Forwarded-For. Each proxy appends the address it received the
// request from, so only the entries added by our own proxies can be trusted: the client
// can put anything at the front. With TL_TRUSTED_PROXY_HOPS proxies in front of this app
// (default 1: the TLS proxy), the client IP is that many entries from the end.
const PROXY_HOPS = Math.max(0, Number(process.env.TL_TRUSTED_PROXY_HOPS ?? "1") || 0);

export function clientIp(xff: string | null, hops = PROXY_HOPS): string | undefined {
  if (!xff || hops === 0) return undefined;
  const parts = xff.split(",").map((p) => p.trim()).filter(Boolean);
  return parts.length >= hops ? parts[parts.length - hops] : undefined;
}

export function isSameOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
