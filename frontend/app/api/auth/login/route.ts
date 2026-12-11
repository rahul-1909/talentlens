import { NextResponse } from "next/server";
import { API_URL, accessCookie, clientIp, isSameOrigin, refreshCookie, sessionMarker, type Tokens } from "@/lib/session";

export async function POST(req: Request) {
  if (!isSameOrigin(req)) return NextResponse.json({ detail: "Bad origin" }, { status: 403 });
  let body: { email?: unknown; password?: unknown };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ detail: "Invalid request" }, { status: 400 });
  }
  if (typeof body.email !== "string" || typeof body.password !== "string") {
    return NextResponse.json({ detail: "E-mail and password are required" }, { status: 400 });
  }
  const form = new URLSearchParams({ username: body.email, password: body.password });
  const headers: Record<string, string> = { "content-type": "application/x-www-form-urlencoded" };
  // The API rate-limits logins per client IP: pass the real one through.
  const ip = clientIp(req.headers.get("x-forwarded-for"));
  if (ip) {
    headers["x-forwarded-for"] = ip; // private deployments: uvicorn trusts the web app
    // Public API hosts (e.g. Render): the API only believes an IP vouched for with the
    // secret shared between the two services.
    const key = process.env.TL_PROXY_SECRET;
    if (key) Object.assign(headers, { "x-tl-client-ip": ip, "x-tl-proxy-key": key });
  }

  const r = await fetch(`${API_URL}/api/v1/auth/login`, { method: "POST", headers, body: form, cache: "no-store" });
  if (!r.ok) {
    const detail = r.status === 429 ? "Too many attempts. Wait a minute and try again." : "Invalid e-mail or password";
    return NextResponse.json({ detail }, { status: r.status === 429 ? 429 : 401 });
  }
  const t = (await r.json()) as Tokens;
  const res = NextResponse.json({ ok: true });
  res.cookies.set(accessCookie(t.access_token, t.expires_in));
  res.cookies.set(refreshCookie(t.refresh_token));
  res.cookies.set(sessionMarker());
  return res;
}
