"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Job } from "@/lib/types";
import { Badge, Button, Card, ErrorNote, inputClass } from "@/components/ui";

function SkillList({
  label,
  hint,
  skills,
  onRemove,
  onMove,
  moveLabel,
  onAdd,
  editable,
}: {
  label: string;
  hint: string;
  skills: string[];
  onRemove: (s: string) => void;
  onMove: (s: string) => void;
  moveLabel: string;
  onAdd: (s: string) => void;
  editable: boolean;
}) {
  const [draft, setDraft] = useState("");
  return (
    <div>
      <div className="text-sm font-medium">{label}</div>
      <p className="mb-2 text-xs text-muted">{hint}</p>
      <div className="flex flex-wrap gap-1.5">
        {skills.map((s) => (
          <span key={s} className="group inline-flex items-center gap-1 rounded-md border border-line bg-canvas py-1 pr-1 pl-2.5 text-sm">
            {s}
            {editable && (
              <>
                <button type="button" onClick={() => onMove(s)} className="rounded px-1 text-xs text-muted hover:bg-line hover:text-ink" title={moveLabel}>
                  {moveLabel}
                </button>
                <button type="button" onClick={() => onRemove(s)} className="rounded px-1 text-muted hover:bg-line hover:text-bad" aria-label={`Remove ${s}`}>
                  ×
                </button>
              </>
            )}
          </span>
        ))}
        {!skills.length && <span className="text-sm text-muted">None</span>}
      </div>
      {editable && (
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const v = draft.trim();
            if (v && !skills.includes(v)) onAdd(v);
            setDraft("");
          }}
        >
          <input value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={60} placeholder="Add a skill, e.g. k8s" className={inputClass + " max-w-60 py-1.5"} />
          <Button type="submit" variant="secondary" className="py-1.5">
            Add
          </Button>
        </form>
      )}
    </div>
  );
}

export function SpecEditor({ job, editable, onSaved }: { job: Job; editable: boolean; onSaved: (j: Job) => void }) {
  const [must, setMust] = useState(job.spec.must_have);
  const [nice, setNice] = useState(job.spec.nice_to_have);
  const [years, setYears] = useState(job.spec.min_years);
  const [editing, setEditing] = useState(!job.spec_confirmed);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const canEdit = editable && editing;

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const saved = await api<Job>(`/jobs/${job.id}/spec`, {
        method: "PUT",
        body: JSON.stringify({ must_have: must, nice_to_have: nice, min_years: years }),
      });
      setMust(saved.spec.must_have); // the API returns canonical names (k8s -> Kubernetes)
      setNice(saved.spec.nice_to_have);
      setEditing(false);
      onSaved(saved);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          Requirements {job.spec_confirmed ? <Badge tone="good">Confirmed</Badge> : <Badge tone="warn">Needs review</Badge>}
        </span>
      }
      action={
        editable && !editing ? (
          <Button variant="ghost" onClick={() => setEditing(true)}>
            Edit
          </Button>
        ) : null
      }
    >
      {!job.spec_confirmed && (
        <p className="mb-5 rounded-md bg-accent-soft px-3 py-2 text-sm text-accent">
          We read these from the job description. Check them: resumes are scored against exactly this list, and nothing is scored until you confirm it.
        </p>
      )}
      <div className="grid gap-6 md:grid-cols-[1fr_1fr_auto]">
        <SkillList
          label="Must-have"
          hint="45% of the score is skill coverage; these count most."
          skills={must}
          editable={canEdit}
          moveLabel="→ nice"
          onAdd={(s) => setMust([...must, s])}
          onRemove={(s) => setMust(must.filter((x) => x !== s))}
          onMove={(s) => {
            setMust(must.filter((x) => x !== s));
            setNice([...nice, s]);
          }}
        />
        <SkillList
          label="Nice to have"
          hint="Adds to the score; never required."
          skills={nice}
          editable={canEdit}
          moveLabel="→ must"
          onAdd={(s) => setNice([...nice, s])}
          onRemove={(s) => setNice(nice.filter((x) => x !== s))}
          onMove={(s) => {
            setNice(nice.filter((x) => x !== s));
            setMust([...must, s]);
          }}
        />
        <div>
          <div className="text-sm font-medium">Minimum years</div>
          <p className="mb-2 text-xs text-muted">In relevant roles. More is never penalised.</p>
          {canEdit ? (
            <input type="number" min={0} max={40} step={0.5} value={years} onChange={(e) => setYears(Number(e.target.value))} className={inputClass + " w-24"} />
          ) : (
            <div className="text-sm">{years}</div>
          )}
        </div>
      </div>
      {canEdit && (
        <div className="mt-6 flex items-center gap-3 border-t border-line pt-4">
          <Button onClick={save} disabled={busy || !must.length}>
            {busy ? "Saving…" : job.spec_confirmed ? "Save changes" : "Confirm requirements"}
          </Button>
          {job.spec_confirmed && (
            <Button variant="ghost" onClick={() => { setMust(job.spec.must_have); setNice(job.spec.nice_to_have); setYears(job.spec.min_years); setEditing(false); }}>
              Cancel
            </Button>
          )}
          {job.spec_confirmed && <span className="text-xs text-muted">Changes apply to resumes uploaded from now on.</span>}
        </div>
      )}
      <div className="mt-3">
        <ErrorNote error={error} />
      </div>
    </Card>
  );
}
