"use client";

import Link from "next/link";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { ChevronLeft } from "./icons";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

export function Button({
  variant = "primary",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost" }) {
  const styles = {
    primary: "bg-accent text-white shadow-sm shadow-accent/20 hover:bg-accent-strong",
    secondary: "bg-panel border border-line text-ink-2 shadow-[var(--shadow-card)] hover:bg-canvas hover:text-ink",
    danger: "bg-panel border border-bad/25 text-bad hover:bg-bad-soft",
    ghost: "text-muted hover:text-ink hover:bg-line-2",
  }[variant];
  return (
    <button
      {...props}
      className={cx(
        "inline-flex h-9 items-center justify-center gap-2 rounded-lg px-3.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        styles,
        className,
      )}
    />
  );
}

export function Card({ title, action, children, className }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-xl border border-line bg-panel shadow-[var(--shadow-card)]", className)}>
      {(title || action) && (
        <header className="flex min-h-12 items-center justify-between gap-4 border-b border-line-2 px-5 py-3">
          <h2 className="text-[13px] font-semibold tracking-tight text-ink">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

const TONES = {
  neutral: "bg-line-2 text-ink-2 border-line",
  accent: "bg-accent-soft text-accent border-accent/15",
  good: "bg-good-soft text-good border-good/15",
  warn: "bg-warn-soft text-warn border-warn/20",
  bad: "bg-bad-soft text-bad border-bad/15",
};

export function Badge({ tone = "neutral", children, title }: { tone?: keyof typeof TONES; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap", TONES[tone])}>
      {children}
    </span>
  );
}

export const RECOMMENDATION: Record<string, { label: string; tone: keyof typeof TONES }> = {
  shortlist: { label: "Shortlist", tone: "good" },
  review: { label: "Review", tone: "warn" },
  not_a_match: { label: "Not a match", tone: "neutral" },
};

export const FLAG_TEXT: Record<string, { label: string; tone: keyof typeof TONES; help: string }> = {
  prompt_injection: { label: "Manipulation attempt", tone: "bad", help: "Hidden instructions aimed at AI screeners were found and removed. A person must review this resume." },
  keyword_stuffing: { label: "Keyword stuffing", tone: "warn", help: "Many skills are listed but few are backed by experience." },
  low_evidence: { label: "Low evidence", tone: "warn", help: "Little in the resume supports the score; treat it with caution." },
  short_resume: { label: "Short resume", tone: "neutral", help: "Very little text to judge from." },
  unverified_llm_evidence: { label: "Unverified AI quotes", tone: "warn", help: "Some quotes from the AI judge were not found in the resume and were discarded." },
  partial_score: { label: "Partial score", tone: "neutral", help: "The AI judge didn't run; the score uses the other three signals only." },
  duplicate: { label: "Duplicate", tone: "neutral", help: "The same file was uploaded more than once." },
};

export const STAGE_LABEL: Record<string, string> = {
  new: "New",
  shortlisted: "Shortlisted",
  interview: "Interview",
  offer: "Offer",
  hired: "Hired",
  declined: "Declined",
};

export function FlagBadges({ flags }: { flags: string[] }) {
  return (
    <span className="flex flex-wrap gap-1">
      {flags.map((f) => {
        const t = FLAG_TEXT[f] ?? { label: f, tone: "neutral" as const, help: "" };
        return (
          <Badge key={f} tone={t.tone} title={t.help}>
            {t.label}
          </Badge>
        );
      })}
    </span>
  );
}

export function ScoreBar({ value, max = 100, tone = "accent" }: { value: number; max?: number; tone?: "accent" | "good" | "warn" }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  const color = { accent: "bg-accent", good: "bg-good", warn: "bg-warn" }[tone];
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-line-2" role="meter" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={max}>
      <div className={cx("h-full rounded-full", color)} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function ErrorNote({ error }: { error?: { message: string; requestId?: string } | null }) {
  if (!error) return null;
  return (
    <p role="alert" className="rounded-md border border-bad/20 bg-bad-soft px-3 py-2 text-sm text-bad">
      {error.message}
      {error.requestId && <span className="ml-2 font-mono text-xs opacity-70">ref {error.requestId.slice(0, 8)}</span>}
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-10 text-center text-sm text-muted">{children}</p>;
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className="text-[13px] font-medium text-ink-2">{label}</span>
      {children}
      {hint && <span className="block text-xs text-muted">{hint}</span>}
    </label>
  );
}

export const inputClass =
  "w-full rounded-lg border border-line bg-panel px-3 py-2 text-sm shadow-[0_1px_1px_rgb(15_23_42/0.03)] placeholder:text-muted/60 focus:border-accent focus:ring-4 focus:ring-accent/10 focus:outline-none transition";

export function formatDate(iso: string) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function PageHeader({
  title,
  description,
  back,
  actions,
  meta,
}: {
  title: ReactNode;
  description?: ReactNode;
  back?: { href: string; label: string };
  actions?: ReactNode;
  meta?: ReactNode;
}) {
  return (
    <div className="mb-8">
      {back && (
        <Link href={back.href} className="mb-3 inline-flex items-center gap-1 text-[13px] text-muted hover:text-ink">
          <ChevronLeft className="h-3.5 w-3.5" />
          {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-[26px] leading-tight font-semibold tracking-tight">{title}</h1>
            {meta}
          </div>
          {description && <p className="mt-1.5 max-w-2xl text-sm text-muted">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function Stat({ label, value, hint, icon }: { label: string; value: ReactNode; hint?: string; icon?: ReactNode }) {
  return (
    <div className="rounded-xl border border-line bg-panel p-4 shadow-[var(--shadow-card)]">
      <div className="flex items-center justify-between text-[13px] text-muted">
        {label}
        {icon && <span className="text-muted/70">{icon}</span>}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-muted">{hint}</div>}
    </div>
  );
}

export function Avatar({ email, size = "md" }: { email: string; size?: "sm" | "md" }) {
  const initials = email.split("@")[0].split(/[._-]+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join("") || "?";
  return (
    <span
      aria-hidden="true"
      className={cx(
        "inline-flex shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-indigo-400 to-violet-600 font-semibold text-white",
        size === "sm" ? "h-7 w-7 text-[11px]" : "h-9 w-9 text-xs",
      )}
    >
      {initials}
    </span>
  );
}
