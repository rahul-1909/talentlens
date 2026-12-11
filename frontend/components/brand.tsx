import { cx } from "./ui";

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cx("h-8 w-8 shrink-0", className)} aria-hidden="true">
      <defs>
        <linearGradient id="tl-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#6366f1" />
          <stop offset="1" stopColor="#4338ca" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill="url(#tl-g)" />
      <circle cx="14.5" cy="14.5" r="6" fill="none" stroke="#fff" strokeWidth="2.4" />
      <path d="M19 19l5 5" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M12 14.6l1.8 1.8 3.2-3.4" fill="none" stroke="#a5b4fc" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function Logo({ tone = "dark" }: { tone?: "dark" | "light" }) {
  return (
    <span className="flex items-center gap-2.5">
      <LogoMark />
      <span className={cx("text-[15px] font-semibold tracking-tight", tone === "light" ? "text-white" : "text-ink")}>
        TalentLens
      </span>
    </span>
  );
}
