"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext } from "react";
import { useApi } from "@/lib/api";
import { can, type User } from "@/lib/types";
import { Avatar, cx } from "@/components/ui";
import { Logo } from "@/components/brand";
import { Briefcase, LogOut, Scroll, ShieldCheck, Users } from "@/components/icons";

const MeContext = createContext<User | undefined>(undefined);
export const useMe = () => useContext(MeContext);

const ROLE_LABEL: Record<string, string> = {
  admin: "Admin",
  recruiter: "Recruiter",
  hiring_manager: "Hiring manager",
  viewer: "Auditor",
};

export function Shell({ children }: { children: React.ReactNode }) {
  const { data: me } = useApi<User>("/auth/me");
  const pathname = usePathname();
  const nav = [
    { href: "/jobs", label: "Jobs", icon: Briefcase, show: true },
    { href: "/audit", label: "Audit log", icon: Scroll, show: can(me?.role, "audit") },
    { href: "/users", label: "Team", icon: Users, show: can(me?.role, "users") },
  ].filter((n) => n.show);

  async function logout() {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.assign("/login");
  }

  return (
    <MeContext.Provider value={me}>
      <div className="min-h-screen lg:flex">
        {/* Sidebar on large screens, a top bar on small ones: one nav, one set of links. */}
        <div className="sticky top-0 z-20 bg-sidebar lg:static lg:w-64 lg:shrink-0">
        <aside className="flex items-center gap-4 px-4 py-3 text-slate-300 lg:sticky lg:top-0 lg:h-screen lg:flex-col lg:items-stretch lg:gap-0 lg:px-3 lg:py-5">
          <Link href="/jobs" className="rounded-lg px-2 lg:mb-7">
            <Logo tone="light" />
          </Link>

          <div className="hidden px-3 pb-2 text-[11px] font-medium tracking-wider text-slate-500 uppercase lg:block">
            Workspace
          </div>
          <nav className="flex gap-1 lg:flex-col" aria-label="Main">
            {nav.map((n) => {
              const active = pathname.startsWith(n.href);
              const Icon = n.icon;
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
                    active ? "bg-white/10 font-medium text-white" : "text-slate-400 hover:bg-white/5 hover:text-white",
                  )}
                >
                  <Icon className={cx("h-4 w-4", active ? "text-indigo-300" : "")} />
                  {n.label}
                </Link>
              );
            })}
          </nav>

          <div className="mt-auto hidden rounded-xl border border-white/10 bg-white/[0.03] p-3 text-xs leading-relaxed text-slate-400 lg:mb-4 lg:block">
            <div className="mb-1 flex items-center gap-1.5 font-medium text-slate-200">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
              Blind review is on
            </div>
            Names and files stay hidden until a person shortlists a candidate.
          </div>

          <div className="ml-auto flex items-center gap-3 lg:ml-0 lg:border-t lg:border-white/10 lg:pt-4">
            {me && (
              <>
                <Avatar email={me.email} size="sm" />
                <div className="hidden min-w-0 flex-1 sm:block">
                  <div className="truncate text-[13px] font-medium text-slate-100">{me.email}</div>
                  <div className="text-xs text-slate-500">{ROLE_LABEL[me.role] ?? me.role}</div>
                </div>
              </>
            )}
            <button
              onClick={logout}
              aria-label="Sign out"
              title="Sign out"
              className="flex items-center gap-1.5 rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white"
            >
              <LogOut className="h-4 w-4" />
              <span className="sm:sr-only">Sign out</span>
            </button>
          </div>
        </aside>
        </div>

        <main className="min-w-0 flex-1">
          <div className="mx-auto max-w-6xl px-5 py-8 lg:px-10 lg:py-10">{children}</div>
        </main>
      </div>
    </MeContext.Provider>
  );
}
