import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { ACCESS_COOKIE, SESSION_MARKER } from "@/lib/session";
import { Shell } from "./shell";

// Optimistic gate only: it keeps signed-out visitors off app pages. Every piece of data
// still comes from the API, which checks the token, the user and the role on each call.
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const jar = await cookies();
  if (!jar.has(ACCESS_COOKIE) && !jar.has(SESSION_MARKER)) redirect("/login");
  return <Shell>{children}</Shell>;
}
