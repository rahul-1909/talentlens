"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, useApi } from "@/lib/api";
import { can, type Job } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, formatDate, inputClass, PageHeader, Stat } from "@/components/ui";
import { Briefcase, Check, ChevronRight, Clock, Plus } from "@/components/icons";
import { useMe } from "../shell";

function NewJob({ onCancel }: { onCancel: () => void }) {
  const router = useRouter();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const job = await api<Job>("/jobs", {
        method: "POST",
        body: JSON.stringify({ title: f.get("title"), description: f.get("description") }),
      });
      router.push(`/jobs/${job.id}`);
    } catch (err) {
      setError(err as ApiError);
      setBusy(false);
    }
  }

  return (
    <Card title="New job" className="mb-6 border-accent/20 ring-4 ring-accent/5">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Job title">
          <input name="title" required minLength={2} maxLength={200} className={inputClass} placeholder="Senior Backend Engineer" />
        </Field>
        <Field label="Job description" hint="Paste the full description. You'll review the requirements we pick out before any resume is scored.">
          <textarea name="description" required minLength={20} maxLength={20000} rows={10} className={inputClass} />
        </Field>
        <ErrorNote error={error} />
        <div className="flex gap-2">
          <Button type="submit" disabled={busy}>
            {busy ? "Reading the description…" : "Create job"}
          </Button>
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Card>
  );
}

export default function JobsPage() {
  const me = useMe();
  const { data: jobs, error, loading } = useApi<Job[]>("/jobs");
  const [creating, setCreating] = useState(false);

  const open = jobs?.filter((j) => j.is_open) ?? [];
  const toReview = open.filter((j) => !j.spec_confirmed).length;

  return (
    <div>
      <PageHeader
        title="Jobs"
        description="Each job ranks its applicants against requirements a person has confirmed."
        actions={
          can(me?.role, "writeJobs") &&
          !creating && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" />
              New job
            </Button>
          )
        }
      />

      {jobs && jobs.length > 0 && (
        <div className="mb-6 grid gap-4 sm:grid-cols-3">
          <Stat label="Open jobs" value={open.length} icon={<Briefcase />} />
          <Stat label="Ready for resumes" value={open.length - toReview} hint="Requirements confirmed" icon={<Check />} />
          <Stat label="Waiting for review" value={toReview} hint="Confirm requirements to start scoring" icon={<Clock />} />
        </div>
      )}

      {creating && <NewJob onCancel={() => setCreating(false)} />}
      <ErrorNote error={error} />

      <div className="overflow-hidden rounded-xl border border-line bg-panel shadow-[var(--shadow-card)]">
        {loading ? (
          <Empty>Loading…</Empty>
        ) : !jobs?.length ? (
          <div className="flex flex-col items-center px-6 py-16 text-center">
            <span className="mb-4 flex h-12 w-12 items-center justify-center rounded-xl bg-accent-soft text-accent">
              <Briefcase className="h-5 w-5" />
            </span>
            <div className="font-medium">No jobs yet</div>
            <p className="mt-1 max-w-sm text-sm text-muted">
              Create a job from its description. You&apos;ll confirm the requirements before any resume is scored.
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-line-2">
            {jobs.map((j) => (
              <li key={j.id}>
                <Link href={`/jobs/${j.id}`} className="group flex items-center gap-4 px-5 py-4 transition-colors hover:bg-canvas/70">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
                    <Briefcase className="h-[18px] w-[18px]" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-medium">{j.title}</span>
                      {!j.spec_confirmed && <Badge tone="warn">Needs review</Badge>}
                      {!j.is_open && <Badge>Closed</Badge>}
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {j.spec.must_have.length ? (
                        <>
                          {j.spec.must_have.slice(0, 5).map((s) => (
                            <span key={s} className="rounded-md bg-line-2 px-1.5 py-0.5 text-[11px] text-ink-2">
                              {s}
                            </span>
                          ))}
                          {j.spec.must_have.length > 5 && (
                            <span className="px-1 text-[11px] text-muted">+{j.spec.must_have.length - 5} more</span>
                          )}
                        </>
                      ) : (
                        <span className="text-sm text-muted">No requirements yet</span>
                      )}
                    </div>
                  </div>
                  <span className="hidden text-[13px] whitespace-nowrap text-muted sm:block">{formatDate(j.created_at)}</span>
                  <ChevronRight className="h-4 w-4 text-muted/50 transition-transform group-hover:translate-x-0.5 group-hover:text-muted" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
