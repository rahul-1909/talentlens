import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { ACCESS_COOKIE, API_URL, REFRESH_COOKIE, SESSION_MARKER, isSameOrigin } from "@/lib/session";

export async function POST(req: Request) {
  if (!isSameOrigin(req)) return NextResponse.json({ detail: "Bad origin" }, { status: 403 });
  const refresh = (await cookies()).get(REFRESH_COOKIE)?.value;
  if (refresh) {
    // Revoke server-side too, so a copied cookie is useless after logout.
    await fetch(`${API_URL}/api/v1/auth/logout`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
      cache: "no-store",
    }).catch(() => undefined);
  }
  const res = NextResponse.json({ ok: true });
  res.cookies.set({ name: ACCESS_COOKIE, value: "", path: "/", maxAge: 0 });
  res.cookies.set({ name: REFRESH_COOKIE, value: "", path: "/api", maxAge: 0 });
  res.cookies.set({ name: SESSION_MARKER, value: "", path: "/", maxAge: 0 });
  return res;
}
