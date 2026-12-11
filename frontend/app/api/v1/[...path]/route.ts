// Backend-for-frontend proxy. The browser calls /api/v1/... on this origin; this handler adds
// the bearer token from the httpOnly cookie, refreshes it when it expires, and forwards to the
// API. The API still does all authorisation: this layer only carries credentials.
import { NextResponse, type NextRequest } from "next/server";
import {
  ACCESS_COOKIE,
  API_URL,
  REFRESH_COOKIE,
  accessCookie,
  isSameOrigin,
  refreshCookie,
  refreshTokens,
  sessionMarker,
  SESSION_MARKER,
  type Tokens,
} from "@/lib/session";

const FORWARD_REQUEST_HEADERS = ["content-type", "accept", "x-request-id"];
const FORWARD_RESPONSE_HEADERS = ["content-type", "content-disposition", "x-request-id"];
const SEGMENT = /^[\w.-]{1,100}$/;

async function handle(req: NextRequest, ctx: RouteContext<"/api/v1/[...path]">) {
  const { path } = await ctx.params;
  // Rebuild the path from validated segments: no "..", no encoded slashes, no surprises.
  if (!path.every((s) => SEGMENT.test(s) && s !== "." && s !== "..")) {
    return NextResponse.json({ detail: "Not found" }, { status: 404 });
  }
  const mutating = req.method !== "GET" && req.method !== "HEAD";
  // CSRF: SameSite=Strict cookies already block cross-site sends; also require same origin
  // and a custom header, which a cross-site form can't set without a CORS preflight.
  if (mutating && (!isSameOrigin(req) || req.headers.get("x-tl-csrf") !== "1")) {
    return NextResponse.json({ detail: "Bad origin" }, { status: 403 });
  }

  const url = `${API_URL}/api/v1/${path.join("/")}${req.nextUrl.search}`;
  const headers = new Headers();
  for (const h of FORWARD_REQUEST_HEADERS) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  const streaming = (req.headers.get("content-type") ?? "").startsWith("multipart/");
  // Small bodies are buffered so the request can be retried after a token refresh.
  // Uploads are streamed straight through and never held whole in memory.
  const body: BodyInit | undefined = !mutating ? undefined : streaming ? (req.body ?? undefined) : await req.arrayBuffer();

  let access = req.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  let renewed: Tokens | null = null;
  if (!access && refresh) {
    renewed = await refreshTokens(refresh);
    access = renewed?.access_token;
  }
  if (!access) {
    const res = NextResponse.json({ detail: "Not authenticated" }, { status: 401 });
    res.cookies.set({ name: SESSION_MARKER, value: "", path: "/", maxAge: 0 });
    return res;
  }

  const send = (token: string) => {
    headers.set("authorization", `Bearer ${token}`);
    return fetch(url, {
      method: req.method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
      ...(streaming ? { duplex: "half" } : {}),
    } as RequestInit);
  };

  let upstream = await send(access);
  if (upstream.status === 401 && refresh && !renewed && !streaming) {
    renewed = await refreshTokens(refresh);
    if (renewed) upstream = await send(renewed.access_token);
  }

  const out = new Headers({ "cache-control": "no-store" });
  for (const h of FORWARD_RESPONSE_HEADERS) {
    const v = upstream.headers.get(h);
    if (v) out.set(h, v);
  }
  const res = new NextResponse(upstream.status === 204 ? null : upstream.body, { status: upstream.status, headers: out });
  if (renewed) {
    res.cookies.set(accessCookie(renewed.access_token, renewed.expires_in));
    res.cookies.set(refreshCookie(renewed.refresh_token));
    res.cookies.set(sessionMarker());
  } else if (upstream.status === 401) {
    res.cookies.set({ name: ACCESS_COOKIE, value: "", path: "/", maxAge: 0 });
    res.cookies.set({ name: SESSION_MARKER, value: "", path: "/", maxAge: 0 });
  }
  return res;
}

export { handle as GET, handle as POST, handle as PUT, handle as DELETE };
