"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Button, Field, inputClass } from "@/components/ui";
import { Logo, LogoMark } from "@/components/brand";
import { EyeOff, Quote, ShieldCheck, UserCheck } from "@/components/icons";

function safeNext(next: string | null): string {
  // Only same-site paths: never redirect to another origin after login.
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/jobs";
}

function LoginForm() {
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const form = new FormData(e.currentTarget);
    try {
      const r = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      if (!r.ok) {
        setError(((await r.json().catch(() => null)) as { detail?: string } | null)?.detail ?? "Sign-in failed");
        return;
      }
      window.location.assign(safeNext(params.get("next")));
    } catch {
      setError("Can't reach the server");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      <Field label="Work e-mail">
        <input name="email" type="email" autoComplete="username" required className={inputClass} placeholder="you@company.com" />
      </Field>
      <Field label="Password">
        <input name="password" type="password" autoComplete="current-password" required minLength={12} className={inputClass} />
      </Field>
      {error && (
        <p role="alert" className="rounded-lg border border-bad/15 bg-bad-soft px-3 py-2 text-sm text-bad">
          {error}
        </p>
      )}
      <Button type="submit" disabled={busy} className="h-10 w-full">
        {busy ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}

const POINTS = [
  { icon: EyeOff, title: "Blind first pass", text: "Names, schools and contact details are hidden from every scorer until a person shortlists." },
  { icon: Quote, title: "Evidence, not vibes", text: "Every skill is shown as used in work, only listed or missing, with the line that proves it." },
  { icon: ShieldCheck, title: "Manipulation caught", text: "Hidden instructions aimed at AI screeners are removed and flagged for a person." },
  { icon: UserCheck, title: "People decide", text: "The system recommends. Every decision is a human one, recorded in the audit log." },
];

export default function LoginPage() {
  return (
    <main className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden overflow-hidden bg-sidebar px-14 py-12 text-white lg:flex lg:flex-col">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-40 -left-40 h-[36rem] w-[36rem] rounded-full bg-indigo-600/30 blur-3xl"
        />
        <div aria-hidden="true" className="pointer-events-none absolute right-0 bottom-0 h-80 w-80 rounded-full bg-violet-600/20 blur-3xl" />
        <div className="relative">
          <Logo tone="light" />
        </div>
        <div className="relative my-auto max-w-lg py-12">
          <p className="mb-3 text-sm font-medium text-indigo-300">Explainable, fair resume screening</p>
          <h1 className="text-4xl leading-[1.15] font-semibold tracking-tight">
            Shortlist on merit.
            <br />
            <span className="text-slate-400">Show the evidence for every score.</span>
          </h1>
          <ul className="mt-10 space-y-5">
            {POINTS.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-3.5">
                <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/10 ring-1 ring-white/10">
                  <Icon className="h-4 w-4 text-indigo-200" />
                </span>
                <div>
                  <div className="text-sm font-medium">{title}</div>
                  <div className="mt-0.5 text-sm leading-relaxed text-slate-400">{text}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-slate-500">
          Recommendations only. Hiring decisions are always made by people.
        </p>
      </section>

      <section className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <div className="mb-8">
            <LogoMark className="mb-6 h-10 w-10 lg:hidden" />
            <h2 className="text-2xl font-semibold tracking-tight">Sign in</h2>
            <p className="mt-1.5 text-sm text-muted">Use the work e-mail your admin invited.</p>
          </div>
          <Suspense>
            <LoginForm />
          </Suspense>
          <p className="mt-8 text-center text-xs text-muted">
            Protected by rate limiting, single-use sessions and an audit trail.
          </p>
        </div>
      </section>
    </main>
  );
}
